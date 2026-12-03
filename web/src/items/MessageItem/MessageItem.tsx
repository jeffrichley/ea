import { Message } from "../../components/Message/Message";
import { useAgent } from "../agents";
import { Markdown } from "../Markdown/Markdown";
import { Attachments, Refs } from "../Refs/Refs";
import { clockTime } from "../time";
import type { MessageItem as MessageItemData } from "../types";

export interface MessageItemProps {
  item: MessageItemData;
}

function Body({ item }: MessageItemProps) {
  return (
    <>
      <Markdown>{item.markdown}</Markdown>
      <Attachments attachments={item.attachments} />
      <Refs refs={item.refs} />
    </>
  );
}

function FromAgent({ item, agentId }: MessageItemProps & { agentId: string }) {
  const agent = useAgent(agentId);
  return (
    <Message kind="agent" from={agent} time={clockTime(item.posted_at)}>
      <Body item={item} />
    </Message>
  );
}

/** Words in a thread: markdown, with any files and refs under it. */
export function MessageItem({ item }: MessageItemProps) {
  if (item.author.kind === "principal") {
    return (
      <Message kind="me">
        <Body item={item} />
      </Message>
    );
  }
  return <FromAgent item={item} agentId={item.author.agent_id} />;
}
