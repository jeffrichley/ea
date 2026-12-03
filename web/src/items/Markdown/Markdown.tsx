import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import styles from "./Markdown.module.css";

// Raw HTML in the source is never rendered (react-markdown's default), and links
// leave the PWA in a new tab without handing it a referrer or an opener.
const components: Components = {
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  ),
};

export interface MarkdownProps {
  children: string;
}

/**
 * An agent's markdown, as GitHub writes it: lists, tables, code, links. Images are
 * not fetched: one could report back to whoever wrote its address, so it shows as its
 * alt text.
 */
export function Markdown({ children }: MarkdownProps) {
  return (
    <div className={styles.markdown}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={components}
        disallowedElements={["img"]}
        unwrapDisallowed
      >
        {children}
      </ReactMarkdown>
    </div>
  );
}
