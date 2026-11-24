import Markdown, { defaultUrlTransform } from "react-markdown";
import remarkGfm from "remark-gfm";
import { remarkFormatNumbers } from "./remarkFormatNumbers";
import "./MarkdownReading.css";

/** Read saved prose as Markdown, without loading images or interpreting HTML. */
export function MarkdownReading({
  text,
  formatNumbers = false,
}: {
  text: string;
  formatNumbers?: boolean;
}) {
  return (
    <div className="markdown-reading">
      <Markdown
        remarkPlugins={
          formatNumbers ? [remarkGfm, remarkFormatNumbers] : [remarkGfm]
        }
        urlTransform={(url) =>
          /^(https?:|mailto:|#)/i.test(url) ? defaultUrlTransform(url) : ""
        }
        components={{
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
