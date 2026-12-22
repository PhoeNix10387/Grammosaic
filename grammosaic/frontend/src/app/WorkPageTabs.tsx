import { useEffect, useRef, useState } from "react";
import { DisclosureIcon, Icon } from "../shared/Icon";

export interface WorkPage {
  id: string;
  title: string;
  tooltip?: string;
  group: "materials" | "processing" | "analyses" | "reports";
}
const groups = [
  { id: "materials", title: "变量" },
  { id: "processing", title: "加工" },
  { id: "analyses", title: "分析" },
  { id: "reports", title: "报告" },
];

export function WorkPageTabs({
  pages,
  active,
  recentPages,
  onSelect,
  onClose,
}: {
  pages: WorkPage[];
  active: string;
  recentPages?: React.RefObject<string[]>;
  onSelect: (id: string) => void;
  onClose: (id: string, fallback: string) => void;
}) {
  const [menu, setMenu] = useState<string>();
  const localPages = useRef<string[]>([]);
  const history = recentPages ?? localPages;
  const root = useRef<HTMLElement>(null);
  useEffect(() => {
    const open = new Set(pages.map(page => page.id));
    history.current = [
      active,
      ...history.current.filter((id) => id !== active && open.has(id)),
    ];
  }, [active, pages]);
  const closePage = (id: string) => {
    const fallback = history.current.find(other =>
      other !== id && pages.some(page => page.id === other));
    const group = pages.find(page => page.id === id)?.group;
    const neighbour = pages.find(page => page.group === group && page.id !== id);
    onClose(id, fallback ?? neighbour?.id ?? "overview");
  };
  const recent = (items: WorkPage[]) =>
    items.find((page) => page.id === active) ??
    history.current
      .map((id) => items.find((page) => page.id === id))
      .find(Boolean) ??
    items[0];
  const dismiss = (group: string) => {
    setMenu(undefined);
    requestAnimationFrame(() =>
      (
        root.current?.querySelector<HTMLButtonElement>(
          `[data-menu="${group}"]`,
        ) ??
        root.current?.querySelector<HTMLButtonElement>(
          `[data-group="${group}"] [role="tab"]`,
        ) ??
        root.current?.querySelector<HTMLButtonElement>('[aria-selected="true"]')
      )?.focus(),
    );
  };
  useEffect(() => {
    if (!menu) return;
    const outside = (event: Event) => {
      if (!root.current?.contains(event.target as Node)) setMenu(undefined);
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    const current = root.current?.querySelector<HTMLButtonElement>('[role="menuitem"][aria-current]');
    (current ?? root.current?.querySelector<HTMLButtonElement>('[role="menuitem"]'))?.focus();
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
    };
  }, [menu]);
  if (!pages.length) return null;
  const hasActivePage = pages.some(page => page.id === active);
  return (
    <nav
      ref={root}
      className="research-page-tabs"
      role="tablist"
      aria-label="研究工作区"
      onKeyDown={(event) => {
        if ((event.target as HTMLElement).closest('[role="menu"]')) return;
        const tabs = Array.from(
          event.currentTarget.querySelectorAll<HTMLButtonElement>(
            '[role="tab"]',
          ),
        );
        const index = tabs.indexOf(event.target as HTMLButtonElement);
        if (index < 0) return;
        const next =
          event.key === "ArrowRight"
            ? (index + 1) % tabs.length
            : event.key === "ArrowLeft"
              ? (index + tabs.length - 1) % tabs.length
              : event.key === "Home"
                ? 0
                : event.key === "End"
                  ? tabs.length - 1
                  : -1;
        if (next >= 0) {
          event.preventDefault();
          tabs[next].focus();
          tabs[next].click();
        }
      }}
    >
      {pages.map((page) => (
        <span hidden key={page.id} id={`workspace-tab-${page.id}`}>
          {page.title}
        </span>
      ))}
      {groups.map((group) => {
        const items = pages.filter((page) => page.group === group.id);
        const page = recent(items);
        if (!page) return null;
        const selected = items.some((item) => item.id === active);
        return (
          <div
            className="research-page-tab"
            data-group={group.id}
            key={group.id}
          >
            <button
              role="tab"
              aria-controls={`workspace-panel-${page.id}`}
              aria-selected={selected}
              tabIndex={selected || (!hasActivePage && page.group === pages[0].group) ? 0 : -1}
              title={page.tooltip ? `${page.title}\n${page.tooltip}` : page.title}
              aria-label={page.title}
              onClick={() => {
                setMenu(undefined);
                if (active !== page.id) onSelect(page.id);
              }}
            >
              <Icon
                name={
                  group.id === "reports"
                    ? "book"
                    : group.id === "processing"
                      ? "flask"
                      : group.id === "materials"
                        ? "search"
                        : "chart"
                }
                size={16}
              />
              <span>{selected ? page.title.replace(/^(分析|资料|加工|结果) · /u, "") : group.title}</span>
            </button>
            {items.length > 1 && (
              <button
                className="work-page-menu-trigger"
                data-menu={group.id}
                title={`切换${group.title}页面（已打开 ${items.length} 页）`}
                aria-label={`切换${group.title}页面`}
                aria-haspopup="menu"
                aria-expanded={menu === group.id}
                onClick={() =>
                  setMenu(menu === group.id ? undefined : group.id)
                }
                onKeyDown={(event) => {
                  if (event.key === "ArrowDown") {
                    event.preventDefault();
                    setMenu(group.id);
                  }
                }}
              >
                <span aria-hidden="true">{items.length} 页</span>
                <DisclosureIcon expanded={menu === group.id} size={12} />
              </button>
            )}
            {selected && (
              <button
                className="icon-button close-analysis"
                aria-label={`收起${page.title}`}
                onClick={() => {
                  closePage(page.id);
                  requestAnimationFrame(() =>
                    (root.current
                      ?.querySelector<HTMLButtonElement>(
                        '[aria-selected="true"]',
                      ) ?? document.getElementById("workspace-overview"))?.focus(),
                  );
                }}
              >
                <Icon name="close" size={13} />
              </button>
            )}
            {menu === group.id && (
              <div
                className="work-page-menu"
                role="menu"
                aria-label={`${group.title}已打开页面`}
                onKeyDown={(event) => {
                  if (event.key === "Escape") {
                    event.preventDefault();
                    dismiss(group.id);
                  }
                  const buttons = Array.from(
                    event.currentTarget.querySelectorAll<HTMLButtonElement>(
                      "button",
                    ),
                  );
                  const index = buttons.indexOf(
                    event.target as HTMLButtonElement,
                  );
                  const next =
                    event.key === "ArrowDown"
                      ? (index + 1) % buttons.length
                      : event.key === "ArrowUp"
                        ? (index + buttons.length - 1) % buttons.length
                        : event.key === "Home"
                          ? 0
                          : event.key === "End"
                            ? buttons.length - 1
                            : -1;
                  if (next >= 0) {
                    event.preventDefault();
                    buttons[next].focus();
                  }
                  if (event.key === "Tab") setMenu(undefined);
                }}
              >
                {items.map((item) => (
                  <div className="work-page-menu-row" key={item.id}>
                    <button
                      role="menuitem"
                      aria-label={item.title}
                      title={item.tooltip}
                      aria-current={active === item.id ? "page" : undefined}
                      onClick={() => {
                        if (active !== item.id) onSelect(item.id);
                        dismiss(group.id);
                      }}
                    >
                      <span>{item.title}</span>
                    </button>
                    <button
                      role="menuitem"
                      aria-label={`收起${item.title}`}
                      onClick={() => {
                        closePage(item.id);
                        dismiss(group.id);
                      }}
                    >
                      <Icon name="close" size={13} />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </nav>
  );
}
