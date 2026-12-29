import { useLayoutEffect, useRef } from "react";
import { Icon } from "../shared/Icon";

export interface WorkPage {
  id: string;
  title: string;
  tooltip?: string;
  group: "materials" | "processing" | "analyses" | "reports";
}

const icons = { materials: "search", processing: "flask", analyses: "chart", reports: "book" } as const;

function PageLabel({ title }: { title: string }) {
  // Keep the distinguishing number outside the two-line title clamp.
  const suffix = title.match(/（(?:分析 )?\d+）$/)?.[0];
  return <>
    <span className="directory-label">{suffix ? title.slice(0, -suffix.length) : title}</span>
    {suffix && <span className="directory-label page-suffix">{suffix}</span>}
  </>;
}

// Focus the actual destination only after the closed reader has disappeared.
export function useWorkPageClose(
  pages: WorkPage[],
  active: string,
  onClose: (id: string) => void,
) {
  const closing = useRef<string | null>(null);
  useLayoutEffect(() => {
    if (closing.current && !pages.some(page => page.id === closing.current)) {
      closing.current = null;
      const current = document.getElementById(`workspace-tab-${active}`)?.closest("button");
      (current ?? document.getElementById("workspace-overview"))?.focus();
    }
  }, [active, pages]);

  return (id: string) => {
    closing.current = id;
    onClose(id);
  };
}

export function WorkPageTabs({ pages, active, onSelect, onClose }: {
  pages: WorkPage[];
  active: string;
  onSelect: (id: string) => void;
  onClose: (id: string) => void;
}) {
  const root = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    root.current?.querySelector('[aria-selected="true"]')?.scrollIntoView?.({ block: "nearest" });
  }, [active]);

  if (!pages.length) return null;
  const selected = pages.find(page => page.id === active) ?? pages[0];
  return (
    <nav
      ref={root}
      className="directory-pages"
      role="tablist"
      aria-label="研究工作区"
      aria-orientation="vertical"
      data-preserve-following
      onKeyDown={event => {
        if (event.altKey || event.ctrlKey || event.metaKey) return;
        const tabs = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]')];
        const index = tabs.indexOf(event.target as HTMLButtonElement);
        if (index < 0) return;
        if (event.key === "Delete") {
          event.preventDefault();
          if (!event.repeat) onClose(pages[index].id);
          return;
        }
        const next = {
          ArrowDown: (index + 1) % tabs.length,
          ArrowRight: (index + 1) % tabs.length,
          ArrowUp: (index + tabs.length - 1) % tabs.length,
          ArrowLeft: (index + tabs.length - 1) % tabs.length,
          Home: 0,
          End: tabs.length - 1,
        }[event.key];
        if (next === undefined) return;
        event.preventDefault();
        tabs[next].focus();
        tabs[next].click();
      }}
    >
      <strong>工作页</strong>
      {pages.map((page, index) => (
        <div className="directory-page" key={page.id}>
          <button
            type="button"
            role="tab"
            id={`workspace-tab-${page.id}`}
            aria-controls={`workspace-panel-${page.id}`}
            aria-selected={page.id === active}
            aria-description={page.tooltip}
            tabIndex={page === selected ? 0 : -1}
            title={page.tooltip ? `${page.title}\n${page.tooltip}` : page.title}
            aria-label={page.title}
            onClick={() => onSelect(page.id)}
          >
            <Icon name={icons[page.group]} size={16} />
            <PageLabel title={page.title} />
            <span className="directory-number" aria-hidden="true">{index + 1}</span>
          </button>
          <button
            type="button"
            className="directory-close"
            title={`关闭工作页 ${page.title}`}
            aria-label={`关闭工作页 ${page.title}`}
            tabIndex={page === selected ? 0 : -1}
            onClick={() => onClose(page.id)}
          >
            <Icon name="close" size={14} />
          </button>
        </div>
      ))}
    </nav>
  );
}
