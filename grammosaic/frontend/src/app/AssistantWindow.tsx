import { useLayoutEffect } from "react";
import { createPortal } from "react-dom";
import { Icon } from "../shared/Icon";
import { useReadingWindow, type ReadingWindow } from "../shared/useReadingWindow";
import "./assistant-window.css";

export function useAssistantWindow(research: string, onRestore: (blocked: boolean) => void) {
  return useReadingWindow(research, "assistant", onRestore);
}

export function AssistantWindowBar({ view, title, onReturn, onReply, onResult }: {
  view: ReadingWindow;
  title: string;
  onReturn: () => void;
  onReply?: () => void;
  onResult?: () => void;
}) {
  useLayoutEffect(() => {
    view.slot.ownerDocument.title = "研究助手　" + title + "　Grammosaic";
  }, [title, view]);
  return createPortal(<>
    <div className="assistant-window-title">
      <strong><Icon name="chat" size={17} />研究助手</strong>
      <span title={title}>{title}</span>
    </div>
    {onReply && <button type="button" className="assistant-window-arrival" aria-label="查看新回复" onClick={onReply}>
      <span role="status">新回复</span><Icon name="reply" size={16} />
    </button>}
    {onResult ? <button type="button" className="assistant-window-arrival" aria-label="在主窗口查看新结果"
      onClick={() => { onResult(); window.focus(); }}>
      <span role="status">新结果</span><Icon name="arrow-right" size={16} />
    </button> : <button type="button" className="text-button" title="前往主窗口" aria-label="前往主窗口"
      onClick={() => window.focus()}><Icon name="locate" size={17} /></button>}
    <button type="button" className="assistant-window-return" onClick={onReturn}>
      <Icon name="contract" size={16} />收回助手
    </button>
  </>, view.header);
}
