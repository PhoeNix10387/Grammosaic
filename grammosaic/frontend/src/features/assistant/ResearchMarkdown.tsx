import { ReadingTable } from "../../shared/ReadingTable";
import Markdown, { defaultUrlTransform } from "react-markdown";
import remarkGfm from "remark-gfm";
import { remarkFormatNumbers } from "../../shared/remarkFormatNumbers";

/** Render the saved text without interpreting HTML or executing embedded code. */
export function ResearchMarkdown({ text }: { text: string }) {
  return (
    <div className="research-markdown">
      <Markdown
        remarkPlugins={[remarkGfm, remarkFormatNumbers]}
        urlTransform={(url) =>
          /^(https?:|mailto:|#)/i.test(url) ? defaultUrlTransform(url) : ""
        }
        components={{
          table: ReadingTable,
          a: ({ children, href }) =>
            href ? (
              <a href={href} target="_blank" rel="noopener noreferrer">
                {children}
              </a>
            ) : (
              <span>{children}</span>
            ),
          img: ({ alt }) => <span>{alt}</span>,
        }}
      >
        {text}
      </Markdown>
    </div>
  );
}
