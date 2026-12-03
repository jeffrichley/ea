import { useId, type ReactNode } from "react";
import { AgentAvatar } from "../../components/AgentAvatar/AgentAvatar";
import { cx } from "../../components/cx";
import { clockTime } from "../time";
import { useAgent } from "../agents";
import styles from "./ItemCard.module.css";

export interface ItemCardProps {
  /** The agent that posted it. */
  agentId: string;
  postedAt: string;
  /** Badges ahead of the time: the kind of ask, who it acts as, overdue. */
  badges: ReactNode;
  title: ReactNode;
  /** Settled: answered, withdrawn or declined, so it no longer asks for anything. */
  settled?: boolean;
  children?: ReactNode;
}

/**
 * The card an agent's ask sits in, in a thread or on Home: who asked and when, what,
 * then the item's own body and actions. It is an article named by its title.
 */
export function ItemCard({
  agentId,
  postedAt,
  badges,
  title,
  settled = false,
  children,
}: ItemCardProps) {
  const agent = useAgent(agentId);
  const titleId = useId();
  return (
    <article
      aria-labelledby={titleId}
      className={cx(styles.card, settled && styles.settled)}
    >
      <div className={styles.meta}>
        {badges}
        <time className={styles.time} dateTime={postedAt}>
          {clockTime(postedAt)}
        </time>
        <span className={styles.who}>
          <AgentAvatar {...agent} size="xs" status="none" />
          <span aria-hidden="true">{agent.name}</span>
        </span>
      </div>
      <h3 id={titleId} className={styles.title}>
        {title}
      </h3>
      {children}
    </article>
  );
}

/** A line of the card's body: the agent's reason, why it waited. */
export function CardNote({ children }: { children: ReactNode }) {
  return <p className={styles.note}>{children}</p>;
}

/** The agent's own words: why it wants to, what it needs. */
export function CardQuote({
  by,
  children,
}: {
  by: string;
  children: ReactNode;
}) {
  return (
    <blockquote className={styles.quote}>
      <span className={styles.quoteBy}>{by}:</span> {children}
    </blockquote>
  );
}

/** The row of buttons an open ask ends with. */
export function CardActions({ children }: { children: ReactNode }) {
  return <div className={styles.actions}>{children}</div>;
}

/** The outcome line of an ask its agent took back. */
export function CardWithdrawn({ by }: { by: string }) {
  return <CardOutcome tone="neutral">Withdrawn by {by}</CardOutcome>;
}

/** How a settled ask ended: "You approved · 3:12 PM". */
export function CardOutcome({
  tone,
  children,
}: {
  tone: "success" | "danger" | "neutral";
  children: ReactNode;
}) {
  return (
    <p className={cx(styles.outcome, styles[tone])}>
      <i aria-hidden="true" />
      {children}
    </p>
  );
}
