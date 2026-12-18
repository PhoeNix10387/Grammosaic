import Markdown, { defaultUrlTransform } from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkCjkFriendly from "remark-cjk-friendly/parseOnly";
import { remarkFormatNumbers } from "./remarkFormatNumbers";
import "./MarkdownReading.css";

const prose = [remarkGfm, remarkCjkFriendly];

/** Read saved prose as Markdown, without loading images or interpreting HTML. */
export function MarkdownReading({
  text,
  formatNumbers = false,
}: {
  text: string;
  formatNumbers?: boolean | "figure";
}) {
  return (
    <div className="markdown-reading">
      <Markdown
        remarkPlugins={
          formatNumbers ? [...prose, [remarkFormatNumbers, { figure: formatNumbers === "figure" }]] : prose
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
