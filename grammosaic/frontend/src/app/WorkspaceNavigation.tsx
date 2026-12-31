import { DraftSettings } from "../shared/browserDrafts";
import { studyHeading } from "../shared/studyHeading";
import { Wordmark } from "./Wordmark";
import { dismissOutside } from "./dismissOutside";
import { useEffect, useRef, useState, type DragEventHandler, type ReactNode, type RefObject } from "react";
import { DisclosureIcon, Icon } from "../shared/Icon";
import { hasResearchElementDrag } from "../shared/ResearchElement";
import { WorkPageTabs, useWorkPageClose, type WorkPage } from "./WorkPageTabs";
import "./workspace-navigation.css";

const resourceActions = [
  { kind: "variables", label: "查找变量", icon: "search" },
  { kind: "upload", label: "上传文件", icon: "upload" },
] as const;
const resourceViews = [
  { kind: "all", label: "全部材料", icon: "library" },
  { kind: "literature", label: "已收藏文献", icon: "book" },
  { kind: "readings", label: "研究笔记", icon: "edit" },
] as const;
type Resource = (typeof resourceActions | typeof resourceViews)[number];

type Props = {
  title: string;
  onRename: (title: string) => void;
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
  onResource: (kind: Resource["kind"]) => void;
  uploading?: boolean;
  onClosePage: (id: string) => void;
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

function StudyName({ title, onRename }: Pick<Props, "title" | "onRename">) {
  const trigger = useRef<HTMLButtonElement>(null);
  const finishKey = useRef<"Enter" | "Escape" | null>(null);
  const [original, setOriginal] = useState<string>();
  useEffect(() => {
    if (finishKey.current) {
      finishKey.current = null;
      trigger.current?.focus();
    }
  }, [original]);

  if (original === undefined) {
    return <button type="button" className="study-name" ref={trigger}
      aria-label={`编辑研究名称，${title}`} title={title}
      onClick={() => setOriginal(title.replace(/[\r\n]+/g, " ").trim())}>
      <span dir="auto">{title}</span><Icon name="edit" size={13}/>
    </button>;
  }
  return <input dir="auto" aria-label="研究名称" aria-description="按 Enter 保存，按 Esc 取消"
    autoFocus defaultValue={original} maxLength={200} onFocus={event => event.currentTarget.select()}
    onKeyDown={event => {
      if (event.key !== "Enter" && event.key !== "Escape") return;
      event.stopPropagation();
      if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
      event.preventDefault();
      finishKey.current = event.key;
      event.currentTarget.blur();
    }}
    onBlur={event => {
      const name = event.currentTarget.value.trim();
      setOriginal(undefined);
      if (finishKey.current === "Escape" || !name || name.length > event.currentTarget.maxLength) return;
      // An assistant title can arrive while the original is still selected.
      if (name !== original && name !== title) onRename(name);
    }}/>;
}

function ResourceMenu({ onResource, uploading }: Pick<Props, "onResource" | "uploading">) {
  const host = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const [entry, setEntry] = useState<"first" | "last">();
  const dismiss = () => {
    setEntry(undefined);
    trigger.current?.focus();
  };
  useEffect(() => {
    if (!entry || !host.current) return;
    const items = host.current.querySelectorAll<HTMLButtonElement>('[role="menuitem"]');
    items[entry === "first" ? 0 : items.length - 1]?.focus();
    return dismissOutside(host.current, () => setEntry(undefined));
  }, [entry]);
  const itemButton = (item: Resource) => (
    <button type="button" role="menuitem" tabIndex={-1} key={item.kind}
      disabled={item.kind === "upload" && uploading}
      onClick={() => { dismiss(); onResource(item.kind); }}>
      <Icon name={item.icon} size={16}/>{item.kind === "upload" && uploading ? "正在上传…" : item.label}
    </button>
  );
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
          const items = [...event.currentTarget.querySelectorAll<HTMLButtonElement>("button:enabled")];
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
        <div role="group" aria-label="获取材料">{resourceActions.map(itemButton)}</div>
        <div role="group" aria-label="查看已有材料">{resourceViews.map(itemButton)}</div>
      </div>}
    </div>
  );
}

export function WorkspaceNavigation(props: Props) {
  const { title, active, pages, focused, assistantOpen, questions, running } = props;
  const report = pages.find(page => page.id === "report");
  const closePage = useWorkPageClose(pages, active, props.onClosePage);
  const [mobile, setMobile] = useState(() => window.innerWidth < 760);
  const [directoryOpen, setDirectoryOpen] = useState(false);
  const directoryHidden = focused || (mobile && !directoryOpen);
  const account = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const menu = account.current;
    if (!menu) return;
    const close = () => {
      if (menu.open) menu.open = false;
    };
    close();
    if (!directoryHidden) return dismissOutside(menu, close);
  }, [active, directoryHidden]);
  const dismissAccount = () => {
    if (!account.current?.open) return;
    account.current.open = false;
    account.current.querySelector("summary")?.focus();
  };
  const directoryToggle = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const resize = () => setMobile(window.innerWidth < 760);
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, []);
  useEffect(() => {
    if (!mobile || focused) setDirectoryOpen(false);
  }, [mobile, focused]);
  const dismissMobileDirectory = () => {
    if (directoryOpen) {
      setDirectoryOpen(false);
      directoryToggle.current?.focus();
    }
  };
  const activeTitle = pages.find(page => page.id === active)?.title ?? "研究图";
  const focusLabel = focused ? "退出专注" : "专注画布";
  const select = (id: string) => {
    dismissMobileDirectory();
    props.onSelect(id);
  };
  return <>
    <header className="study-bar" aria-label="当前研究">
      <button className="study-brand" title="我的研究／新研究" aria-label="我的研究／新研究"
        aria-haspopup="dialog" onClick={props.onChoose} hidden={focused}>
        <Wordmark />
      </button>
      {mobile && !focused && <button type="button" className="study-tool" ref={directoryToggle} data-preserve-following
        aria-label="研究目录" title="研究目录" aria-controls="study-directory" aria-expanded={directoryOpen}
        onClick={() => setDirectoryOpen(!directoryOpen)}
        onKeyDown={event => {
          if (event.key === "Escape" && directoryOpen) {
            event.stopPropagation();
            dismissMobileDirectory();
          }
        }}>
        <Icon name={directoryOpen ? "close" : "panel-left"} size={18}/>
      </button>}
      {props.readingTools}
      <div className="study-heading">
        {focused ? <>
          <Icon name="expand" size={16}/>
          <span aria-label={activeTitle} title={activeTitle}>{studyHeading(activeTitle)}</span>
        </> : <StudyName title={title} onRename={props.onRename}/>}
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
      {!focused && <ResourceMenu uploading={props.uploading} onResource={kind => {
        dismissMobileDirectory();
        props.onResource(kind);
      }} />}
      <button className="study-tool workspace-follow" hidden={focused}
        aria-pressed={props.following} aria-label="跟随助手"
        title={props.following ? "正在跟随已保存的研究成果，点击暂停" : "返回最新成果并继续跟随"}
        onClick={props.onFollow}>
        <Icon name={props.following ? "pause" : "play"} size={15}/>
        <span>{props.following ? "跟随中" : "跟随助手"}</span>
      </button>
      <span className="study-divider" hidden={focused} />
      <button type="button" id="workspace-focus" className="study-tool"
        aria-pressed={focused} aria-label={focusLabel} title={focused ? `${focusLabel}（Esc）` : focusLabel}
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
        onClick={() => { dismissMobileDirectory(); props.onAssistant(!assistantOpen); }}>
        <Icon name={props.onRecall ? "window" : "chat"} size={17} /><span>{props.onRecall ? "独立助手" : "助手"}</span>
      </button>
      {props.onRecall && <button type="button" className="study-tool" aria-label="收回助手" title="收回助手"
        onClick={props.onRecall}><Icon name="contract" size={16} /><span>收回</span></button>}
    </header>
    <aside className="workspace-sidebar study-directory" id="study-directory" aria-label="工作台导航"
      hidden={directoryHidden} onKeyDown={event => {
        if (event.key !== "Escape" || !directoryOpen) return;
        event.preventDefault();
        event.stopPropagation();
        dismissMobileDirectory();
      }}>
      <div className="directory-heading">
        <Icon name="panel-left" size={18}/><span>研究目录</span>
      </div>
      <div className="study-index">
        <button id="workspace-overview" className="sidebar-button" aria-label="研究图"
          aria-current={active === "overview" ? "page" : undefined}
          title="研究图" onClick={() => select("overview")}>
          <Icon name="overview" size={18}/><span>研究图</span>
        </button>
        <button id="workspace-history-toggle" className="sidebar-button"
          aria-label="研究记录" title="研究记录" aria-controls="workspace-panel-history"
          aria-haspopup="dialog" aria-expanded={props.historyOpen}
          onClick={() => { dismissMobileDirectory(); props.onHistory(); }}>
          <Icon name="history" size={18}/><span>研究记录</span>
        </button>
        <button className="sidebar-button" aria-label="打开研究报告"
          title="打开当前研究报告"
          aria-current={active === "report" ? "page" : undefined}
          aria-controls={report ? "workspace-panel-report" : undefined}
          onClick={() => { dismissMobileDirectory(); props.onReport(); }}>
          <Icon name="book" size={18}/>
          <span id={report && !focused ? "workspace-tab-report" : undefined}>研究报告</span>
        </button>
        <div className="directory-scroll">
          {questions.length > 0 && <nav aria-label="研究问题" className="directory-questions">
            <strong>研究问题</strong>
            {questions.map((question, index) => (
              <button key={question.id} type="button" title={question.text} aria-label={question.text}
                aria-current={question.id === props.activeQuestion ? "location" : undefined}
                onClick={() => { dismissMobileDirectory(); props.onQuestion(question.id); }}>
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
        onClick={() => { dismissMobileDirectory(); running.open(); }}>
        <Icon name="loader" size={16}/>
        <span>正在处理<span className="directory-label">{running.label}</span></span>
      </button>}
      <details ref={account} className="account-menu" onKeyDown={event => {
        if (event.key !== "Escape" || !event.currentTarget.open) return;
        event.stopPropagation();
        dismissAccount();
      }}>
        <summary className="sidebar-button" aria-label={"账户 " + props.username}
          title={"账户 " + props.username}><Icon name="user" size={19}/></summary>
        <div onClick={event => {
          if ((event.target as Element).closest("button")) dismissAccount();
        }}>
          <DraftSettings/>
          <button type="button" onClick={props.onLogout}>退出账户</button>
        </div>
      </details>
    </aside>
  </>;
}
