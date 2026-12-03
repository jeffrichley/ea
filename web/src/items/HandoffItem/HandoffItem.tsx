import { AgentAvatar } from "../../components/AgentAvatar/AgentAvatar";
import { Badge } from "../../components/Badge/Badge";
import { useAgent } from "../agents";
import { Refs } from "../Refs/Refs";
import type { HandoffItem as HandoffItemData } from "../types";
import styles from "./HandoffItem.module.css";

export interface HandoffItemProps {
  item: HandoffItemData;
}

function From({ agentId }: { agentId: string }) {
  return <>{useAgent(agentId).name}</>;
}

/** The thread changing hands, with the brief the new holder reads first. */
export function HandoffItem({ item }: HandoffItemProps) {
  const to = useAgent(item.to_agent_id);
  const count = item.messages_before;
  return (
    <div className={styles.handoff}>
      <p className={styles.line}>
        <span className={styles.chip}>
          {item.from.kind === "principal" ? (
            "You"
          ) : (
            <From agentId={item.from.agent_id} />
          )}{" "}
          handed this thread to <AgentAvatar {...to} size="xs" status="none" />
          <b>{to.name}</b>
        </span>
      </p>
      <details className={styles.brief}>
        <summary className={styles.summary}>
          <span className={styles.title}>
            Brief for {to.name}
            {item.auto_written && <Badge>Written by ea</Badge>}
          </span>
          <small className={styles.count}>
            {count} message{count === 1 ? "" : "s"} before this · full thread on
            request
          </small>
        </summary>
        <div className={styles.body}>
          <p className={styles.text}>{item.brief.gist}</p>
          <p className={styles.reason}>Why: {item.reason}</p>
          <Refs refs={item.brief.refs} />
        </div>
      </details>
    </div>
  );
}
