import { AgentAvatar } from "../../components/AgentAvatar/AgentAvatar";
import { Badge } from "../../components/Badge/Badge";
import { cx } from "../../components/cx";
import { useAgent } from "../agents";
import { Refs } from "../Refs/Refs";
import { ThreadLink } from "../ThreadLink/ThreadLink";
import type { ChildResultItem as ChildResultItemData } from "../types";
import styles from "./ChildResultItem.module.css";

export interface ChildResultItemProps {
  item: ChildResultItemData;
}

/** What a child thread came to, posted back into the thread that opened it. */
export function ChildResultItem({ item }: ChildResultItemProps) {
  const agent = useAgent(item.agent_id);
  const done = item.outcome === "done";
  return (
    <section
      aria-label={`Result from ${item.child_thread.title}`}
      className={cx(styles.result, !done && styles.blocked)}
    >
      <div className={styles.head}>
        <AgentAvatar {...agent} size="xs" status="none" />
        <span className={styles.from}>
          From <ThreadLink thread={item.child_thread} />
        </span>
        <Badge tone={done ? "success" : "warning"} shape="pill">
          {done ? "Done" : "Blocked, needs input"}
        </Badge>
      </div>
      <p className={styles.gist}>{item.gist}</p>
      <Refs refs={item.refs} />
    </section>
  );
}
