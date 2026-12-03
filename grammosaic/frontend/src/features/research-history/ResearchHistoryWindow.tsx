import type { ComponentProps } from "react";
import { Icon } from "../../shared/Icon";
import { Modal } from "../../shared/Modal";
import { ResearchHistoryView } from "./ResearchHistoryView";

type Props = Omit<
  ComponentProps<typeof ResearchHistoryView>,
  "active" | "directory"
> & {
  close: () => void;
  openDirectory: () => void;
  busy: boolean;
  pathError: string;
  retryPath: () => void;
  deliveryError: string;
  retryDelivery: () => void;
};

export function ResearchHistoryWindow({
  close,
  openDirectory,
  busy,
  pathError,
  retryPath,
  deliveryError,
  retryDelivery,
  ...view
}: Props) {
  return (
    <Modal
      title="研究历程"
      headingContent={view.question && <span className="history-study-question" title={view.question}>{view.question}</span>}
      layout="reading"
      className="research-path-window"
      close={close}
      discussionReference={
        view.selection?.activity_id || view.selection?.source
          ? {
              kind: "activity",
              activity_id: view.selection.activity_id,
              source: view.selection.source,
            }
          : { kind: "research_path" }
      }
    >
      <div
        className="research-path-window-content"
        role="region"
        id="workspace-panel-overview"
        aria-labelledby="workspace-history-toggle"
        aria-busy={busy}
      >
        {busy && view.path && (
          <span className="overview-refresh" role="status">
            正在更新研究路径…
          </span>
        )}
        {deliveryError && (
          <p role="alert">
            研究交付暂未读取：{deliveryError}
            <button onClick={retryDelivery}>重新读取交付</button>
          </p>
        )}
        {pathError && (
          <div role="alert">
            研究路径暂未更新：{pathError}
            <button onClick={retryPath}>重新读取</button>
          </div>
        )}
        <ResearchHistoryView
          {...view}
          active
          directory={
            <button
              type="button"
              className="icon-button"
              aria-label="打开工作目录"
              title="打开已有工作"
              data-preserve-following
              aria-haspopup="dialog"
              onClick={openDirectory}
            >
              <Icon name="folder" size={16} />
            </button>
          }
        />
      </div>
    </Modal>
  );
}
