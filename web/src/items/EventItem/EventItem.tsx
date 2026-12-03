import type { ReactNode } from "react";
import { cx } from "../../components/cx";
import { useAgent } from "../agents";
import { ThreadLink } from "../ThreadLink/ThreadLink";
import type { Author, EventDetail, EventItem as EventItemData } from "../types";
import styles from "./EventItem.module.css";

export interface EventItemProps {
  item: EventItemData;
}

type Tone = "neutral" | "waiting" | "warning" | "danger";

function Name({ id }: { id: string }) {
  return <>{useAgent(id).name}</>;
}

function by(author: Author): ReactNode {
  return author.kind === "principal" ? "you" : <Name id={author.agent_id} />;
}

function describe(event: EventDetail): { tone: Tone; text: ReactNode } {
  switch (event.kind) {
    case "holder_changed":
      return {
        tone: "neutral",
        text: (
          <>
            <Name id={event.to_agent_id} /> holds this thread now · handed over
            by {by(event.by)}
          </>
        ),
      };
    case "mention_opened":
      return {
        tone: "neutral",
        text: (
          <>
            You asked <Name id={event.agent_id} />
          </>
        ),
      };
    case "mention_waiting":
      return {
        tone: "waiting",
        text: (
          <>
            Waiting on <Name id={event.agent_id} />
          </>
        ),
      };
    case "mention_answered":
      return {
        tone: "neutral",
        text: (
          <>
            <Name id={event.agent_id} /> answered your @mention
          </>
        ),
      };
    case "thread_linked": {
      const lead = {
        child: { to: "Opened a child thread:", from: "Opened from" },
        split: { to: "Split off into", from: "Split from" },
      }[event.link][event.direction];
      return {
        tone: "neutral",
        text: (
          <>
            {lead} <ThreadLink thread={event.thread} />
          </>
        ),
      };
    }
    case "run_failed":
      return {
        tone: "danger",
        text: (
          <>
            <Name id={event.agent_id} />
            ’s run failed: {event.reason}
          </>
        ),
      };
    case "cap_hit":
      return {
        tone: "warning",
        text: (
          <>
            <Name id={event.agent_id} /> hit its cap: {event.cap}
          </>
        ),
      };
  }
}

/** What the daemon notes in a thread: a quiet line, centred between the items. */
export function EventItem({ item }: EventItemProps) {
  const { tone, text } = describe(item.event);
  return (
    <p className={cx(styles.event, styles[tone])}>
      <i aria-hidden="true" />
      <span>{text}</span>
    </p>
  );
}
