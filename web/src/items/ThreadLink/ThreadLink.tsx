import type { ThreadLink as ThreadLinkData } from "../types";
import styles from "./ThreadLink.module.css";

/**
 * A link to another thread, by its title. `/threads/<id>` is a placeholder route
 * until the PWA shell decides its routes.
 */
export function ThreadLink({ thread }: { thread: ThreadLinkData }) {
  return (
    <a
      className={styles.link}
      href={`/threads/${encodeURIComponent(thread.id)}`}
    >
      {thread.title} <span aria-hidden="true">→</span>
    </a>
  );
}
