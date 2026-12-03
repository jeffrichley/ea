import { AgentAvatar } from "../../components/AgentAvatar/AgentAvatar";
import { Badge } from "../../components/Badge/Badge";
import { cx } from "../../components/cx";
import { ProgressBar } from "../../components/ProgressBar/ProgressBar";
import { useAgent } from "../agents";
import type { ProgressItem as ProgressItemData } from "../types";
import styles from "./ProgressItem.module.css";

export interface ProgressItemProps {
  item: ProgressItemData;
}

const badge = {
  running: { tone: "accent", text: "Working" },
  done: { tone: "success", text: "Done" },
  failed: { tone: "danger", text: "Failed" },
  cancelled: { tone: "neutral", text: "Cancelled" },
  blocked: { tone: "warning", text: "Blocked" },
} as const;

/** One task's live progress, updated in place until it settles done or failed. */
export function ProgressItem({ item }: ProgressItemProps) {
  const agent = useAgent(item.agent_id);
  const { tone, text } = badge[item.status];
  return (
    <section
      aria-label={`${agent.name}: ${item.step}`}
      className={cx(styles.progress, styles[item.status])}
    >
      <div className={styles.head}>
        {item.status === "running" ? (
          <span className={styles.spinner} aria-hidden="true" />
        ) : (
          <AgentAvatar {...agent} size="xs" status="none" />
        )}
        <b className={styles.step}>{item.step}</b>
        <Badge tone={tone} shape="pill">
          {text}
          {item.status === "running" &&
            item.percent !== null &&
            ` · ${String(Math.round(item.percent))}%`}
        </Badge>
      </div>
      {item.status === "running" && item.percent !== null && (
        <ProgressBar label={item.step} value={item.percent} />
      )}
      <p className={styles.latest}>{item.latest}</p>
    </section>
  );
}
