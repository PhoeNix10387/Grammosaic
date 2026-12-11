import { ReadingTable } from "../../shared/ReadingTable";
import Markdown, { defaultUrlTransform } from "react-markdown";
import remarkGfm from "remark-gfm";
import { remarkFormatNumbers } from "../../shared/remarkFormatNumbers";
import type { PathTarget } from "../../shared/api/workspace";
import type { Task } from "./taskState";

/** Render the saved text without interpreting HTML or executing embedded code. */
export function ResearchMarkdown({ text, task, onOpenDelivery }: {
  text: string;
  task?: Pick<Task, "reply_links">;
  onOpenDelivery?: (target: PathTarget) => void;
}) {
  function savedFile(url: string) {
    if (!onOpenDelivery || !task?.reply_links) return;
    try {
      const key = decodeURIComponent(url);
      return Object.hasOwn(task.reply_links, key) ? task.reply_links[key] : undefined;
    } catch {
      return undefined;
    }
  }
  return (
    <div className="research-markdown">
      <Markdown
        remarkPlugins={[remarkGfm, remarkFormatNumbers]}
        urlTransform={(url) =>
          savedFile(url) || /^(https?:|mailto:|#)/i.test(url) ? defaultUrlTransform(url) : ""
        }
        components={{
          table: ReadingTable,
          a: ({ children, href }) => {
            const file = href && savedFile(href);
            if (file) return (
              <button type="button" className="assistant-file-link" onClick={() => onOpenDelivery?.(file)}>
                {children}
              </button>
            );
            return href ? (
              <a href={href} target="_blank" rel="noopener noreferrer">
                {children}
              </a>
            ) : (
              <span>{children}</span>
            );
          },
          img: ({ alt }) => <span>{alt}</span>,
        }}
      >
        {text}
      </Markdown>
    </div>
  );
}
