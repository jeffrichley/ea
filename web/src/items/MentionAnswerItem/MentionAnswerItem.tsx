import { AgentAvatar } from "../../components/AgentAvatar/AgentAvatar";
import { Message } from "../../components/Message/Message";
import { useAgent } from "../agents";
import { Markdown } from "../Markdown/Markdown";
import { ThreadLink } from "../ThreadLink/ThreadLink";
import type { MentionAnswerItem as MentionAnswerItemData } from "../types";
import styles from "./MentionAnswerItem.module.css";

export interface MentionAnswerItemProps {
  item: MentionAnswerItemData;
}

/**
 * A mentioned agent's reply: an aside that doesn't take the thread, or, when the work
 * is bigger, a link to the child thread doing it.
 */
export function MentionAnswerItem({ item }: MentionAnswerItemProps) {
  const agent = useAgent(item.agent_id);
  if ("answer" in item) {
    return (
      <Message kind="consult" from={agent}>
        <Markdown>{item.answer}</Markdown>
      </Message>
    );
  }
  return (
    <p className={styles.spawn}>
      <AgentAvatar {...agent} size="xs" status="none" />
      <span>
        {agent.name} took your @mention to its own thread:{" "}
        <ThreadLink thread={item.child_thread} />
      </span>
    </p>
  );
}
