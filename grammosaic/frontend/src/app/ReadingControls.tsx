import { useEffect, useId, useRef, useState } from "react";
import { Icon } from "../shared/Icon";
import { stopName } from "./readingTrail";
import type { useReadingTrail } from "./useReadingTrail";

type Props = {
  trail: ReturnType<typeof useReadingTrail>;
  resume?: () => void;
};

export function ReadingControls({ trail, resume }: Props) {
  const [expanded, show] = useState(false);
  const holder = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const id = useId();
  const { back, forward, closed, undo } = trail;
  useEffect(() => {
    if (!expanded) return;
    const dismiss = (event: Event) => {
      if (
        event.target instanceof Node &&
        !holder.current?.contains(event.target)
      )
        show(false);
    };
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("focusin", dismiss);
    return () => {
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("focusin", dismiss);
    };
  }, [expanded]);
  const title = (prefix: string, stop?: typeof back) =>
    prefix + (stop ? stopName(stop) : "");
  const step = (direction: "previous" | "next") => {
    show(false);
    trail.move(direction);
  };
  return (
    <div
      className="reading-controls"
      role="group"
      aria-label="浏览位置"
      ref={holder}
      onKeyDown={(event) => {
        if (event.key === "Escape" && expanded) {
          event.stopPropagation();
          show(false);
          trigger.current?.focus();
        }
      }}
    >
      <button
        type="button"
        title={title("返回", back)}
        aria-label={title("返回", back)}
        disabled={!back}
        onClick={() => step("previous")}
      >
        <Icon name="arrow-left" size={17} />
      </button>
      <button
        type="button"
        title={forward ? title("前进到", forward) : "前进"}
        aria-label={forward ? title("前进到", forward) : "前进"}
        disabled={!forward}
        onClick={() => step("next")}
      >
        <Icon name="arrow-right" size={17} />
      </button>
      <button
        type="button"
        ref={trigger}
        title="最近关闭的工作页"
        aria-label="最近关闭的工作页"
        aria-expanded={expanded}
        aria-controls={expanded ? id : undefined}
        disabled={!closed.length}
        onClick={() => show(!expanded)}
      >
        <Icon name="history" size={16} />
      </button>
      {expanded && !!closed.length && (
        <div className="recent-pages" id={id}>
          <strong>最近关闭</strong>
          {closed.map((item) => {
            const label = stopName(item);
            return (
              <button
                key={item.id}
                title={label === item.title ? label : item.title + "\n" + label}
                onClick={() => {
                  trigger.current?.focus();
                  show(false);
                  trail.reopen(item);
                }}
              >
                <span>{item.title}</span>
                {label !== item.title && (
                  <small>
                    {label.startsWith(item.title + "，")
                      ? label.slice(item.title.length + 1)
                      : label}
                  </small>
                )}
              </button>
            );
          })}
        </div>
      )}
      {resume && (
        <button
          type="button"
          className="resume-window-reading"
          onClick={resume}
        >
          继续上次阅读
        </button>
      )}
      {undo && (
        <div className="closed-receipt" role="status" key={undo.id}>
          <span title={undo.title}>已关闭「{undo.title}」</span>
          <button type="button" onClick={() => trail.reopen(undo)}>
            撤销关闭
          </button>
          <button
            type="button"
            aria-label="收起关闭提示"
            onClick={trail.dismiss}
          >
            <Icon name="close" size={14} />
          </button>
        </div>
      )}
    </div>
  );
}
