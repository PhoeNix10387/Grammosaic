import { useLayoutEffect, useRef, type RefObject } from "react";
import { Icon } from "../shared/Icon";

export interface WorkPage {
  id: string;
  title: string;
  tooltip?: string;
  group: "materials" | "processing" | "analyses" | "reports";
}

const icons = { materials: "search", processing: "flask", analyses: "chart", reports: "book" } as const;

// The report has a permanent place in the directory, but shares the same
// visit history and keyboard return path as the other readers.
export function useWorkPageClose(
  pages: WorkPage[],
  active: string,
  recentPages: RefObject<string[]>,
  onClose: (id: string, fallback: string) => void,
) {
  const closing = useRef<string | null>(null);
  useLayoutEffect(() => {
    const open = new Set(pages.map(page => page.id));
    const recent = recentPages.current.filter(id => id !== active && open.has(id));
    recentPages.current = open.has(active) ? [active, ...recent] : recent;
    if (closing.current && !open.has(closing.current)) {
      closing.current = null;
      const current = document.getElementById(`workspace-tab-${active}`)?.closest("button");
      (current ?? document.getElementById("workspace-overview"))?.focus();
    }
  }, [active, pages, recentPages]);

  return (id: string) => {
    const previous = recentPages.current.find(other =>
      other !== id && pages.some(page => page.id === other));
    const group = pages.find(page => page.id === id)?.group;
    const sibling = pages.find(page => page.group === group && page.id !== id);
    closing.current = id;
    onClose(id, previous ?? sibling?.id ?? "overview");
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
            <span className="directory-label">{page.title}</span>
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
