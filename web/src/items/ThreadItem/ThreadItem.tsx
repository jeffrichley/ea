import {
  ApprovalRequest,
  type ApprovalDecision,
} from "../ApprovalRequest/ApprovalRequest";
import { ChildResultItem } from "../ChildResultItem/ChildResultItem";
import { ChoiceItem, type ChoiceDecision } from "../ChoiceItem/ChoiceItem";
import { EventItem } from "../EventItem/EventItem";
import { GistItem } from "../GistItem/GistItem";
import { HandoffItem } from "../HandoffItem/HandoffItem";
import { MentionAnswerItem } from "../MentionAnswerItem/MentionAnswerItem";
import { MessageItem } from "../MessageItem/MessageItem";
import { ProgressItem } from "../ProgressItem/ProgressItem";
import { SecretRequest } from "../SecretRequest/SecretRequest";
import type { Item, ItemType, SecretRequestItem, UnknownItem } from "../types";

/** The newest schema version of each type this PWA draws. */
const drawn: Record<ItemType, number> = {
  message: 1,
  approval_request: 1,
  choice: 1,
  progress: 1,
  handoff: 1,
  mention_answer: 1,
  child_result: 1,
  secret_request: 1,
  event: 1,
};

function isDrawn(item: Item | UnknownItem): item is Item {
  if ("unreadable" in item) return false;
  const newest = (drawn as Record<string, number | undefined>)[item.type];
  return newest !== undefined && item.schema_version <= newest;
}

export interface ThreadItemProps {
  item: Item | UnknownItem;
  onApprovalAnswer?: (itemId: string, decision: ApprovalDecision) => void;
  onChoiceAnswer?: (itemId: string, decision: ChoiceDecision) => void;
  onSecretSupply?: (itemId: string, value: string) => void;
  onSecretConnect?: (item: SecretRequestItem) => void;
  onSecretDecline?: (itemId: string) => void;
}

/**
 * Any item, drawn by its type. One of a type or schema version this PWA doesn't know
 * is drawn as its gist.
 */
export function ThreadItem({
  item,
  onApprovalAnswer,
  onChoiceAnswer,
  onSecretSupply,
  onSecretConnect,
  onSecretDecline,
}: ThreadItemProps) {
  if (!isDrawn(item)) return <GistItem item={item} />;
  switch (item.type) {
    case "message":
      return <MessageItem item={item} />;
    case "approval_request":
      return (
        <ApprovalRequest
          item={item}
          onAnswer={(decision) => onApprovalAnswer?.(item.id, decision)}
        />
      );
    case "choice":
      return (
        <ChoiceItem
          item={item}
          onAnswer={(decision) => onChoiceAnswer?.(item.id, decision)}
        />
      );
    case "progress":
      return <ProgressItem item={item} />;
    case "handoff":
      return <HandoffItem item={item} />;
    case "mention_answer":
      return <MentionAnswerItem item={item} />;
    case "child_result":
      return <ChildResultItem item={item} />;
    case "secret_request":
      return (
        <SecretRequest
          item={item}
          onSupply={(value) => onSecretSupply?.(item.id, value)}
          onConnect={() => onSecretConnect?.(item)}
          onDecline={() => onSecretDecline?.(item.id)}
        />
      );
    case "event":
      return <EventItem item={item} />;
  }
}
