import type { ReactNode } from "react";
import { AgentAvatar } from "../AgentAvatar/AgentAvatar";
import type { Agent } from "../agent";
import { cx } from "../cx";
import a11y from "../visuallyHidden.module.css";
import styles from "./Message.module.css";

export type MessageProps =
  /** What you wrote: right-aligned, in the accent. */
  | { kind: "me"; children: ReactNode }
  /** What an agent wrote. */
  | { kind: "agent"; from: Agent; time?: string; children: ReactNode }
  /** An agent answering your @mention without taking the thread: indented, dashed. */
  | { kind: "consult"; from: Agent; children: ReactNode }
  /**
   * An agent writing now. Announcing it is the thread's job (its live region), since
   * a region mounted already filled is not read out.
   */
  | { kind: "typing"; from: Agent };

/** "@Name" in your own text stands out, as the prototype marks a mention. */
function withMentions(children: ReactNode): ReactNode {
  if (typeof children !== "string") return children;
  return children.split(/(@[\p{L}\p{N}_-]+)/u).map((part, i) =>
    part.startsWith("@") ? (
      <b key={i} className={styles.mention}>
        {part}
      </b>
    ) : (
      part
    ),
  );
}

function byline(props: Exclude<MessageProps, { kind: "me" }>): string {
  switch (props.kind) {
    case "agent":
      return [props.from.name, props.time].filter(Boolean).join(" · ");
    case "consult":
      return `${props.from.name} · answered your @mention · didn’t take the thread`;
    case "typing":
      return props.from.name;
  }
}

export function Message(props: MessageProps) {
  if (props.kind === "me") {
    return (
      <div className={cx(styles.message, styles.me)}>
        <div className={styles.bubble}>{withMentions(props.children)}</div>
      </div>
    );
  }
  return (
    <div className={cx(styles.message, styles[props.kind])}>
      <span className={styles.avatar}>
        <AgentAvatar
          {...props.from}
          size={props.kind === "consult" ? "xs" : "sm"}
          status="none"
        />
      </span>
      <div>
        <p
          className={styles.byline}
          aria-hidden={props.kind === "typing" || undefined}
        >
          {byline(props)}
        </p>
        {props.kind === "typing" ? (
          <div className={cx(styles.bubble, styles.dots)}>
            <span className={a11y.hidden}>{props.from.name} is typing</span>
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
