import type { ReactNode } from "react";
import { AgentAvatar } from "../AgentAvatar/AgentAvatar";
import type { Agent } from "../agent";
import { cx } from "../cx";
import styles from "./Message.module.css";

export type MessageProps =
  /** What you wrote: right-aligned, in the accent. */
  | { kind: "me"; children: ReactNode }
  /** What an agent wrote. */
  | { kind: "agent"; from: Agent; time?: string; children: ReactNode }
  /** An agent answering your @mention without taking the thread. */
  | { kind: "consult"; from: Agent; children: ReactNode }
  /** An agent writing now. */
  | { kind: "typing"; from: Agent };

/** "@Name" in your own text stands out, as the prototype marks a mention. */
function withMentions(children: ReactNode): ReactNode {
  if (typeof children !== "string") return children;
  return children.split(/(@\w+)/).map((part, i) =>
    part.startsWith("@") ? (
      <b key={i} className={styles.mention}>
        {part}
      </b>
    ) : (
      part
    ),
  );
}

export function Message(props: MessageProps) {
  if (props.kind === "me") {
    return (
      <div className={cx(styles.message, styles.me)}>
        <div className={styles.bubble}>{withMentions(props.children)}</div>
      </div>
    );
  }
  const { from } = props;
  const byline =
    props.kind === "agent"
      ? [from.name, props.time].filter(Boolean).join(" · ")
      : props.kind === "consult"
        ? `${from.name} · answered your @mention · didn’t take the thread`
        : from.name;
  return (
    <div className={cx(styles.message, styles[props.kind])}>
      <AgentAvatar
        name={from.name}
        icon={from.icon}
        palette={from.palette}
        size="sm"
      />
      <div>
        <p
          className={styles.byline}
          aria-hidden={props.kind === "typing" || undefined}
        >
          {byline}
        </p>
        {props.kind === "typing" ? (
          <div
            role="status"
            aria-label={`${from.name} is typing`}
            className={cx(styles.bubble, styles.dots)}
          >
            <i />
            <i />
            <i />
          </div>
        ) : (
          <div className={styles.bubble}>{props.children}</div>
        )}
      </div>
    </div>
  );
}
