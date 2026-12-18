import { DraftSettings } from "../shared/browserDrafts";
import { studyHeading } from "../shared/studyHeading";
import { Wordmark } from "./Wordmark";
import { useState, type DragEventHandler, type ReactNode, type RefObject } from "react";
import { Icon } from "../shared/Icon";
import { hasResearchElementDrag } from "../shared/ResearchElement";
import type { WorkPage } from "./WorkPageTabs";
import "./workspace-navigation.css";

type Props = {
  title: string;
  username: string;
  active: string;
  pages: WorkPage[];
  focused: boolean;
  onFocus: () => void;
  onChoose: () => void;
  onLogout: () => void;
  onSelect: (id: string) => void;
  onReport: () => void;
  historyOpen: boolean;
  onHistory: () => void;
  materialsOpen: boolean;
  onMaterials: (open: boolean) => void;
  assistantOpen: boolean;
  onAssistant: (open: boolean) => void;
  onRecall?: () => void;
  progress?: ReactNode;
  onReply?: () => void;
  onResult?: () => void;
  returnReport?: { title: string; open: () => void };
  onDragOver: DragEventHandler<HTMLButtonElement>;
  onDrop: DragEventHandler<HTMLButtonElement>;
  following: boolean;
  onFollow: () => void;
  statusRef: RefObject<HTMLDivElement | null>;
  graphToolbarRef?: (host: HTMLDivElement | null) => void;
  layout?: ReactNode;
  pinned?: ReactNode;
};

export function WorkspaceNavigation(props: Props) {
  const { title, active, pages, focused, assistantOpen, materialsOpen } = props;
  const directory = pages.filter(page => page.group !== "reports");
  const [expanded, setExpanded] = useState(false);
  const dismissNarrowDirectory = () => {
    if (window.innerWidth < 960) setExpanded(false);
  };
  const activeTitle = pages.find(page => page.id === active)?.title ?? "研究图";
  const heading = focused ? activeTitle : title;
  const focusLabel = focused ? "退出沉浸" : "专注画布";
  const select = (id: string) => {
    props.onSelect(id);
    dismissNarrowDirectory();
  };
  return <>
    <header className="study-bar" aria-label="当前研究">
      <button className="study-brand" title="我的研究／新研究" aria-label="我的研究／新研究"
        aria-haspopup="dialog" onClick={props.onChoose} hidden={focused}>
        <Wordmark />
      </button>
      <div className="study-heading" title={heading}>
        {focused && <Icon name="expand" size={16}/>}
        <span aria-label={heading}>{studyHeading(heading)}</span>
      </div>
      {props.graphToolbarRef && <div className="study-graph-tools" ref={props.graphToolbarRef}/>}
      <div className="study-work-status" ref={props.statusRef} />
      {props.progress}
      {props.pinned}
      {props.returnReport && <button type="button" className="study-tool study-reply"
        aria-label="返回报告" title={"返回报告\n" + props.returnReport.title} onClick={props.returnReport.open}>
        <Icon name="arrow-left" size={16}/><span>返回报告</span>
      </button>}
      {props.onResult && <button type="button" className="study-tool study-reply"
        aria-label="查看新结果" title="查看新结果" onClick={props.onResult}>
        <span role="status">新结果</span><Icon name="arrow-right" size={16}/>
      </button>}
      {props.onReply && <button type="button" className="study-tool study-reply"
        aria-label="查看新回复" title="查看新回复" onClick={props.onReply}>
        <span role="status">新回复</span><Icon name="reply" size={16}/>
      </button>}
      <button className="study-tool workspace-follow" hidden={focused}
        aria-pressed={props.following} aria-label="跟随助手"
        title={props.following ? "正在跟随已保存的研究成果，点击暂停" : "返回最新成果并继续跟随"}
        onClick={props.onFollow}>
        <Icon name={props.following ? "pause" : "play"} size={15}/>
        <span>{props.following ? "跟随中" : "跟随助手"}</span>
      </button>
      <span className="study-divider" hidden={focused} />
      <button type="button" id="workspace-focus" className="study-tool"
        aria-pressed={focused} aria-label={focusLabel} title={focused ? "退出沉浸（Esc）" : focusLabel}
        onClick={props.onFocus}>
        <Icon name={focused ? "contract" : "expand"} size={16}/>
        <span>{focusLabel}</span>
      </button>
      {props.layout}
      <button id="workspace-assistant-toggle" className="study-tool study-assistant"
        aria-label={props.onRecall ? "前往独立助手" : assistantOpen ? "收起助手" : "打开助手"}
        title={props.onRecall ? "前往独立助手" : assistantOpen ? "收起助手" : "打开助手"}
        aria-expanded={props.onRecall ? undefined : assistantOpen} aria-controls={props.onRecall ? undefined : "workspace-assistant"}
        onDragEnter={event => {
          if (!props.onRecall && hasResearchElementDrag(event.dataTransfer)) props.onAssistant(true);
        }}
        onDragOver={props.onDragOver} onDrop={props.onDrop}
        onClick={() => { dismissNarrowDirectory(); props.onAssistant(!assistantOpen); }}>
        <Icon name={props.onRecall ? "window" : "chat"} size={17} /><span>{props.onRecall ? "独立助手" : "助手"}</span>
      </button>
      {props.onRecall && <button type="button" className="study-tool" aria-label="收回助手" title="收回助手"
        onClick={props.onRecall}><Icon name="contract" size={16} /><span>收回</span></button>}
    </header>
    <aside className="workspace-sidebar study-directory" aria-label="工作台导航"
      hidden={focused} data-expanded={expanded}>
      <button className="sidebar-button directory-switch" aria-expanded={expanded}
        aria-label={expanded ? "收起目录" : "展开目录"} title={expanded ? "收起目录" : "展开目录"}
        onClick={() => setExpanded(!expanded)}>
        <Icon name="panel-left" size={18}/><span>研究目录</span>
      </button>
      <div className="study-index">
        <button id="workspace-overview" className="sidebar-button" aria-label="研究图"
          aria-current={active === "overview" ? "page" : undefined}
          title="研究图" onClick={() => select("overview")}>
          <Icon name="overview" size={18}/><span>研究图</span>
        </button>
        <button id="workspace-materials-toggle" className="sidebar-button"
          aria-label={materialsOpen ? "收起材料架" : "打开材料架"} title="材料架"
          aria-expanded={materialsOpen} aria-controls="workspace-materials"
          onDragEnter={event => {
            if (hasResearchElementDrag(event.dataTransfer)) props.onMaterials(true);
          }}
          onClick={() => { dismissNarrowDirectory(); props.onMaterials(!materialsOpen); }}>
          <Icon name="library" size={18}/><span>材料</span>
        </button>
        <span className="sidebar-divider" />
        <button id="workspace-history-toggle" className="sidebar-button"
          aria-label="研究记录" title="研究记录" aria-controls="workspace-panel-history"
          aria-haspopup="dialog" aria-expanded={props.historyOpen} onClick={props.onHistory}>
          <Icon name="history" size={18}/><span>{expanded ? "研究记录" : "记录"}</span>
        </button>
        <button className="sidebar-button" aria-label="打开研究报告" title="研究报告"
          aria-current={active === "report" ? "page" : undefined}
          aria-controls={pages.some(page => page.id === "report") ? "workspace-panel-report" : undefined}
          onClick={() => { dismissNarrowDirectory(); props.onReport(); }}>
          <Icon name="book" size={18}/><span>报告</span>
        </button>
        {expanded && directory.length > 0 &&
          <nav className="directory-pages" aria-label="已打开的工作页">
            <strong>已打开的工作页</strong>
            <div>
              {directory.map(page => <button key={page.id}
                title={[page.title, page.tooltip].filter(Boolean).join("\n")}
                aria-current={active === page.id ? "page" : undefined}
                onClick={() => select(page.id)}>
                <Icon name={page.group === "analyses" ? "chart" : page.group === "processing" ? "flask" : "search"} size={16}/>
                <span>{page.title}</span>
              </button>)}
            </div>
          </nav>}
      </div>
      <details className="account-menu" onKeyDown={event => {
        if (event.key !== "Escape") return;
        event.currentTarget.open = false;
        event.currentTarget.querySelector("summary")?.focus();
        event.stopPropagation();
      }}>
        <summary className="sidebar-button" aria-label={"账户 " + props.username}
          title={"账户 " + props.username}><Icon name="user" size={19}/></summary>
        <div><DraftSettings/><button onClick={props.onLogout}>退出账户</button></div>
      </details>
    </aside>
  </>;
}
