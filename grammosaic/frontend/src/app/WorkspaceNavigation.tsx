import { DraftSettings } from "../shared/browserDrafts";
import { studyHeading } from "../shared/studyHeading";
import { Wordmark } from "./Wordmark";
import { useEffect, useRef, useState, type DragEventHandler, type ReactNode, type RefObject } from "react";
import { DisclosureIcon, Icon } from "../shared/Icon";
import { hasResearchElementDrag } from "../shared/ResearchElement";
import { WorkPageTabs, useWorkPageClose, type WorkPage } from "./WorkPageTabs";
import "./workspace-navigation.css";

const resources = [
  { kind: "variables", label: "查找变量", icon: "search" },
  { kind: "files", label: "上传文件", icon: "folder" },
  { kind: "literature", label: "查看文献", icon: "book" },
  { kind: "readings", label: "研究笔记", icon: "edit" },
  { kind: "all", label: "全部材料", icon: "library" },
] as const;

type Props = {
  title: string;
  username: string;
  active: string;
  pages: WorkPage[];
  readingTools?: ReactNode;
  focused: boolean;
  onFocus: () => void;
  onChoose: () => void;
  onLogout: () => void;
  onSelect: (id: string) => void;
  onReport: () => void;
  historyOpen: boolean;
  onHistory: () => void;
  questions: { id: string; text: string }[];
  activeQuestion?: string;
  onQuestion: (id: string) => void;
  onResource: (kind: typeof resources[number]["kind"]) => void;
  onClosePage: (id: string, fallback: string) => void;
  recentPages: RefObject<string[]>;
  running?: { label: string; open: () => void };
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

function ResourceMenu({ onResource }: Pick<Props, "onResource">) {
  const host = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const [entry, setEntry] = useState<"first" | "last">();
  const dismiss = () => {
    setEntry(undefined);
    trigger.current?.focus();
  };
  useEffect(() => {
    if (!entry) return;
    const outside = (event: Event) => {
      if (!host.current?.contains(event.target as Node)) setEntry(undefined);
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    host.current?.querySelector<HTMLButtonElement>(`[role="menuitem"]:${entry}-child`)?.focus();
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
    };
  }, [entry]);
  return (
    <div className="resource-picker" ref={host}>
      <button type="button" id="workspace-resource-toggle" ref={trigger} className="study-tool"
        aria-haspopup="menu" aria-expanded={!!entry} aria-controls={entry && "workspace-resources"}
        aria-label="查找与导入" title="查找与导入"
        onClick={() => setEntry(entry ? undefined : "first")}
        onKeyDown={event => {
          if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
          event.preventDefault();
          setEntry(event.key === "ArrowUp" ? "last" : "first");
        }}
        onDragEnter={event => {
          if (hasResearchElementDrag(event.dataTransfer)) onResource("all");
        }}>
        <Icon name="search" size={16}/><span>查找与导入</span><DisclosureIcon expanded={!!entry} size={12}/>
      </button>
      {entry && <div role="menu" id="workspace-resources" className="layout-options"
        aria-label="查找与导入" onKeyDown={event => {
          if (event.key === "Escape" || event.key === "Tab") {
            if (event.key === "Escape") {
              event.preventDefault();
              event.stopPropagation();
            }
            dismiss();
            return;
          }
          const items = [...event.currentTarget.querySelectorAll("button")];
          const index = items.indexOf(event.target as HTMLButtonElement);
          const next = {
            Home: 0,
            End: items.length - 1,
            ArrowDown: (index + 1) % items.length,
            ArrowUp: (index + items.length - 1) % items.length,
          }[event.key];
          if (next === undefined) return;
          event.preventDefault();
          items[next].focus();
        }}>
        {resources.map(item => (
          <button type="button" role="menuitem" tabIndex={-1} key={item.kind}
            onClick={() => { dismiss(); onResource(item.kind); }}>
            <Icon name={item.icon} size={16}/>{item.label}
          </button>
        ))}
      </div>}
    </div>
  );
}

export function WorkspaceNavigation(props: Props) {
  const { title, active, pages, focused, assistantOpen, questions, running } = props;
  const report = pages.find(page => page.id === "report");
  const closePage = useWorkPageClose(pages, active, props.recentPages, props.onClosePage);
  const [desktop, setDesktop] = useState(() => window.innerWidth >= 960);
  const [wideOpen, setWideOpen] = useState(true);
  const [narrowOpen, setNarrowOpen] = useState(false);
  const expanded = desktop ? wideOpen : narrowOpen;
  const setExpanded = desktop ? setWideOpen : setNarrowOpen;
  useEffect(() => {
    const resize = () => {
      setDesktop(window.innerWidth >= 960);
      if (window.innerWidth >= 960) setNarrowOpen(false);
    };
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, []);
  const dismissNarrowDirectory = () => {
    if (!desktop) setNarrowOpen(false);
  };
  const activeTitle = pages.find(page => page.id === active)?.title ?? "研究图";
  const heading = focused ? activeTitle : title;
  const focusLabel = focused ? "退出沉浸" : "专注画布";
  const select = (id: string) => {
    dismissNarrowDirectory();
    props.onSelect(id);
  };
  return <>
    <header className="study-bar" aria-label="当前研究">
      <button className="study-brand" title="我的研究／新研究" aria-label="我的研究／新研究"
        aria-haspopup="dialog" onClick={props.onChoose} hidden={focused}>
        <Wordmark />
      </button>
      {props.readingTools}
      <div className="study-heading" title={heading}>
        {focused && <Icon name="expand" size={16}/>}
        <span aria-label={heading}>{studyHeading(heading)}</span>
      </div>
      {props.graphToolbarRef && <div className="study-graph-tools" ref={props.graphToolbarRef}/>}
      <div className="study-work-status" ref={props.statusRef} />
      {!focused && <ResourceMenu onResource={kind => {
        dismissNarrowDirectory();
        props.onResource(kind);
      }} />}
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
      hidden={focused} data-expanded={expanded} onKeyDown={event => {
        if (event.key !== "Escape" || !expanded) return;
        event.preventDefault();
        event.stopPropagation();
        setExpanded(false);
        event.currentTarget.querySelector<HTMLButtonElement>(".directory-switch")?.focus();
      }}>
      <button className="sidebar-button directory-switch" aria-expanded={expanded} data-preserve-following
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
        <button id="workspace-history-toggle" className="sidebar-button"
          aria-label="研究记录" title="研究记录" aria-controls="workspace-panel-history"
          aria-haspopup="dialog" aria-expanded={props.historyOpen}
          onClick={() => { dismissNarrowDirectory(); props.onHistory(); }}>
          <Icon name="history" size={18}/><span>{expanded ? "研究记录" : "记录"}</span>
        </button>
        <div className="directory-report">
          <button className="sidebar-button" aria-label="打开研究报告"
            title={report?.tooltip ? "研究报告\n" + report.tooltip : "研究报告"}
            aria-current={active === "report" ? "page" : undefined}
            aria-controls={report ? "workspace-panel-report" : undefined}
            onClick={() => { dismissNarrowDirectory(); props.onReport(); }}>
            <Icon name="book" size={18}/>
            <span hidden={!expanded} id={report && !focused ? "workspace-tab-report" : undefined}>研究报告</span>
            {!expanded && <span>报告</span>}
          </button>
          {report && <button type="button" aria-label="关闭工作页 研究报告" title="关闭工作页 研究报告"
            className="directory-close" onClick={() => closePage("report")}>
            <Icon name="close" size={14}/>
          </button>}
        </div>
        <div className="directory-scroll">
          {questions.length > 0 && <nav aria-label="研究问题" className="directory-questions">
            <strong>{expanded ? "研究问题" : "问题"}</strong>
            {questions.map((question, index) => (
              <button key={question.id} type="button" title={question.text} aria-label={question.text}
                aria-current={question.id === props.activeQuestion ? "location" : undefined}
                onClick={() => { dismissNarrowDirectory(); props.onQuestion(question.id); }}>
                <span className="directory-number" aria-hidden="true">{index + 1}</span>
                <span className="directory-label">{question.text}</span>
              </button>
            ))}
          </nav>}
          {!focused && <WorkPageTabs pages={pages.filter(page => page !== report)}
            active={active} onSelect={select} onClose={closePage}/>}
        </div>
      </div>
      {running && <button type="button" className="sidebar-button directory-running"
        aria-label={`正在处理，${running.label}`} title={`正在处理，${running.label}`}
        onClick={() => { dismissNarrowDirectory(); running.open(); }}>
        <Icon name="loader" size={16}/>
        <span>{expanded ? <>正在处理<span className="directory-label">{running.label}</span></> : "运行中"}</span>
      </button>}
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
