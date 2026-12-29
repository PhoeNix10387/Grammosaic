import { useEffect, useRef, useState } from "react";
import { DisclosureIcon, Icon, type IconName } from "../shared/Icon";
import type { Placement } from "../shared/WorkspacePanel";

const choices: { placement: Placement; title: string; icon: IconName }[] = [
  { placement: "right", title: "助手在右侧", icon: "panel-right" },
  { placement: "left", title: "助手在左侧", icon: "panel-left" },
  { placement: "bottom", title: "助手在底部", icon: "panel-bottom" },
  { placement: "floating", title: "自由浮动", icon: "undock" },
];

export function LayoutMenu({ placement, onPlace, onReset, hasWindows, hidden, onHide, detached, onDetach, comparison }: {
  comparison?: {label: string; run: () => void};
  placement: Placement;
  onPlace: (value: Placement) => void;
  onReset: () => void;
  hasWindows: boolean;
  hidden: boolean;
  onHide: () => void;
  detached: boolean;
  onDetach: () => void;
}) {
  const [open, setOpen] = useState(false);
  const host = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const dismiss = () => {
    setOpen(false);
    trigger.current?.focus();
  };
  useEffect(() => {
    if (!open) return;
    const outside = (event: Event) => {
      if (!host.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    host.current?.querySelector<HTMLButtonElement>('[aria-pressed="true"]')?.focus();
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
    };
  }, [open]);
  const hideLabel = hidden ? "恢复浮窗" : "暂隐浮窗";
  return <>
    {hasWindows && <button className="study-tool" aria-label={hideLabel} title={hideLabel} onClick={onHide}>
      <Icon name={hidden ? "show" : "hide"} size={16} /><span>{hideLabel}</span>
    </button>}
    <div className="layout-picker" ref={host} onKeyDown={event => {
      if (!open) return;
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        dismiss();
      } else if (["ArrowUp", "ArrowDown"].includes(event.key)) {
        event.preventDefault();
        const options = [...event.currentTarget.querySelectorAll<HTMLButtonElement>(".layout-options button")];
        const step = event.key === "ArrowDown" ? 1 : -1;
        options[(options.indexOf(document.activeElement as HTMLButtonElement) + step + options.length) % options.length].focus();
      }
    }}>
      <button className="study-tool" id="workspace-layout" ref={trigger} type="button" aria-expanded={open}
        aria-label="工作台布局" title="工作台布局" onClick={() => setOpen(!open)}>
        <Icon name="layout" size={16} /><span>布局</span><DisclosureIcon expanded={open} size={12}/>
      </button>
      {open && <div className="layout-options" role="group" aria-label="工作台布局选项">
        {comparison && <>
          <small>并列阅读</small>
          <button type="button" onClick={() => { comparison.run(); dismiss(); }}>
            <Icon name="compare" size={17}/>{comparison.label}
          </button>
        </>}
        <small>仅本次研究</small>
        <button type="button" aria-pressed={detached} onClick={() => { dismiss(); onDetach(); }}>
          <Icon name="window" size={17}/>助手独立窗口
          {detached && <Icon name="check" size={14}/>}
        </button>
        <small>为同类工作页记住位置</small>
        {choices.map(item => <button key={item.placement} type="button"
          aria-pressed={!detached && placement === item.placement}
          onClick={() => { onPlace(item.placement); dismiss(); }}>
          <Icon name={item.icon} size={17}/>{item.title}
          {!detached && placement === item.placement && <Icon name="check" size={14}/>}
        </button>)}
        <button type="button" onClick={() => { onReset(); dismiss(); }}><Icon name="history" size={16}/>恢复默认停靠</button>
      </div>}
    </div>
  </>;
}
