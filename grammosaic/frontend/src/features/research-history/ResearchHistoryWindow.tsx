import { studyHeading } from "../../shared/studyHeading";
import { Modal } from "../../shared/Modal";
import { ResearchHistoryView, type HistoryViewProps } from "./ResearchHistoryView";

type Props = HistoryViewProps & {
  close: () => void;
  pathError: string;
  retryPath: () => void;
  deliveryError: string;
  retryDelivery: () => void;
};

export function ResearchHistoryWindow({
  close,
  pathError,
  retryPath,
  deliveryError,
  retryDelivery,
  ...view
}: Props) {
  const title = view.catalog?.inquiry?.title || view.question;
  return (
    <Modal
      title={view.activityMode ? (view.selection?.activity_id ? "研究活动" : "研究判断") : "研究记录"}
      headingContent={
        title &&
        !view.activityMode && (
          <span className="history-study-question" title={title}>
            {studyHeading(title)}
          </span>
        )
      }
      layout="reading"
      dockPlace={view.reader?.dock}
      className="research-path-window"
      close={close}
      discussionReference={
        // The record reader anchors a turn on its first message. This is a
        // navigation cursor, not a second quotation of the author's question.
        view.selection?.source?.kind === "message" ? null :
        view.selection?.activity_id || view.selection?.source
          ? {
              kind: "activity",
              activity_id: view.selection.activity_id,
              source: view.selection.source,
            }
          : null
      }
    >
      <div
        className="research-path-window-content"
        role="region"
        id="workspace-panel-history"
        aria-labelledby={view.activityMode ? undefined : "workspace-history-toggle"}
        aria-label={view.activityMode ? "活动与判断" : undefined}
      >
        {deliveryError && (
          <p role="alert">
            研究交付暂未读取：{deliveryError}
            <button onClick={retryDelivery}>重新读取交付</button>
          </p>
        )}
        {pathError && (
          <div role="alert">
            研究记录暂未更新：{pathError}
            <button onClick={retryPath}>重新读取</button>
          </div>
        )}
        <ResearchHistoryView {...view} />
      </div>
    </Modal>
  );
}
