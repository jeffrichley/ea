/*
 * The typed items agents, the daemon and the principal post into a thread, as decided
 * in Thread items (#31) and Integrations (#38). Hand-written for now: the PWA shell
 * swaps them for the types generated from the daemon's OpenAPI schema. Fields are
 * snake_case, as the daemon's schema will be.
 */

/** Who wrote an item that both the principal and an agent can post. */
export type Author =
  { kind: "principal" } | { kind: "agent"; agent_id: string };

/** What every item carries, whatever its type. */
export interface ItemBase {
  id: string;
  /** Bumped when an item type's shape changes; unknown versions render as their gist. */
  schema_version: number;
  /** One line saying what the item is, for web push and later channels. */
  gist: string;
  /** ISO 8601. */
  posted_at: string;
}

/** A pointer to something ea holds: a ledger task, a thread, a memory, a file, a page. */
export interface Ref {
  kind: "task" | "thread" | "memory" | "file" | "url";
  id: string;
  label: string;
}

export interface Attachment {
  id: string;
  name: string;
  media_type: string;
  size_bytes: number;
  /** Where the file can be opened; not every shown attachment has one. */
  url?: string;
}

/** A thread named from inside another one: a child, a split, a spin-off. */
export interface ThreadLink {
  id: string;
  title: string;
}

/** Who answered, when and from where (#31, 18). Only the principal answers. */
export interface Answered {
  at: string;
  /** "pwa" now; Telegram and others later. */
  via: string;
}

// ---- message ----

export interface MessageItem extends ItemBase {
  type: "message";
  author: Author;
  markdown: string;
  attachments: readonly Attachment[];
  refs: readonly Ref[];
}

/** Where an approval or choice stands (#31, 16, 18). Overdue is still answerable. */
export type AskState = "open" | "answered" | "withdrawn" | "overdue";

/** Whether the ask still waits on the principal. */
export function isOpen(state: AskState): boolean {
  return state === "open" || state === "overdue";
}

// ---- approval request ----

/** Why the daemon held the action for the principal, computed by the daemon (#31, 7). */
export type WaitReason =
  | { kind: "level"; level: string }
  | { kind: "rule"; rule: string }
  | { kind: "in_training" }
  | { kind: "no_rule" };

/** The one exact action an approval binds (#31, 14). */
export interface ApprovalAction {
  /** "mail.send", "shop.refund". */
  kind: string;
  /** What it does, in a line: "Refund order #4417 in full ($38.50)". */
  summary: string;
  /** Who or what it acts on: "Dr. Okafor’s office", "order #4417". */
  target: string;
  /** "you": sent in the principal's name; "agent": done as the agent itself. */
  acts_as: "you" | "agent";
  /** The text the action sends, if any: the email, the reply. */
  payload: string | null;
  /** Whether the principal may edit the payload and approve the edit. */
  payload_editable: boolean;
}

export type ApprovalAnswer = Answered &
  (
    | {
        decision: "approved";
        /** Set when the principal edited the payload: this is what was approved. */
        edited_payload: string | null;
        /** Set when "On its own next time" was ticked: the scope saved as a rule. */
        standing_rule_scope: string | null;
      }
    | { decision: "declined" }
  );

export interface ApprovalRequestItem extends ItemBase {
  type: "approval_request";
  agent_id: string;
  action: ApprovalAction;
  /** The agent's "why I want to". */
  why: string;
  waited_because: WaitReason;
  /** The scope "On its own next time" would save; the principal may only narrow it. */
  proposed_rule_scope: string | null;
  needed_by: string | null;
  state: AskState;
  answer: ApprovalAnswer | null;
}

// ---- choice ----

export interface ChoiceOption {
  id: string;
  label: string;
  detail: string | null;
}

export type ChoiceAnswer = Answered &
  ({ option_id: string } | { something_else: string });

export interface ChoiceItem extends ItemBase {
  type: "choice";
  agent_id: string;
  question: string;
  /** Two to six. */
  options: readonly ChoiceOption[];
  recommended_option_id: string;
  /** Whether the principal may type an answer of their own instead. */
  allow_something_else: boolean;
  state: AskState;
  answer: ChoiceAnswer | null;
}

// ---- progress ----

/** One live item per task per thread, updated in place (#31, 9). */
export interface ProgressItem extends ItemBase {
  type: "progress";
  agent_id: string;
  task_id: string;
  step: string;
  /** Left out when the agent can't say how far along it is. */
  percent: number | null;
  latest: string;
  /** Cancelled and blocked come from the task's own state, never from the agent. */
  status: "running" | "done" | "failed" | "cancelled" | "blocked";
}

// ---- handoff ----

export interface HandoffItem extends ItemBase {
  type: "handoff";
  from: Author;
  to_agent_id: string;
  reason: string;
  brief: { gist: string; refs: readonly Ref[] };
  /** The daemon wrote the brief because the hander-off didn't. */
  auto_written: boolean;
  /** How many messages came before it, which the new holder can read on request. */
  messages_before: number;
}

// ---- mention answer ----

export type MentionAnswerItem = ItemBase & {
  type: "mention_answer";
  agent_id: string;
  mention_id: string;
} & (
    | { answer: string; not_taking_over: true }
    /** The work is big enough for its own thread: a link to it instead of an answer. */
    | { child_thread: ThreadLink }
  );

// ---- child result ----

export interface ChildResultItem extends ItemBase {
  type: "child_result";
  agent_id: string;
  child_thread: ThreadLink;
  outcome: "done" | "blocked";
  refs: readonly Ref[];
}

// ---- secret request ----

export interface SecretRequestItem extends ItemBase {
  type: "secret_request";
  agent_id: string;
  /** The vault name: "agentmail_api_key". */
  name: string;
  why: string;
  /** What the secret lets the agent do. */
  unlocks: string;
  help_url: string | null;
  /** Whether it is an act secret, the kind that lets an agent change things. */
  act: boolean;
  /** "paste": a masked box; "connect": a Connect button for OAuth. */
  method:
    | { kind: "paste" }
    | {
        kind: "connect";
        provider: string;
        /** The account alias the token is kept under, and how far it reaches. */
        account: string;
        access: "read" | "act";
      };
  state: "open" | "supplied" | "declined" | "withdrawn";
  /** Never the value: it goes straight to the vault (#38, 9). */
  answer:
    | (Answered & { how: "supplied" | "linked" | "connected" | "declined" })
    | null;
}

// ---- events, posted by the daemon only ----

export type EventDetail =
  | {
      kind: "holder_changed";
      by: Author;
      from_agent_id: string;
      to_agent_id: string;
    }
  | { kind: "mention_opened"; mention_id: string; agent_id: string }
  | { kind: "mention_waiting"; mention_id: string; agent_id: string }
  | { kind: "mention_answered"; mention_id: string; agent_id: string }
  | {
      kind: "thread_linked";
      link: "child" | "split";
      /** "to": this thread opened the other; "from": this one was opened from it. */
      direction: "to" | "from";
      thread: ThreadLink;
    }
  | { kind: "run_failed"; agent_id: string; reason: string }
  | { kind: "cap_hit"; agent_id: string; cap: string }
  /** A note the daemon's gist says in full: a stopped run, a usage limit. */
  | { kind: "note"; text: string };

export interface EventItem extends ItemBase {
  type: "event";
  event: EventDetail;
}

/** Every item type this PWA knows how to draw. */
export type Item =
  | MessageItem
  | ApprovalRequestItem
  | ChoiceItem
  | ProgressItem
  | HandoffItem
  | MentionAnswerItem
  | ChildResultItem
  | SecretRequestItem
  | EventItem;

export type ItemType = Item["type"];

/** An item from a newer daemon, or of a type this PWA predates: drawn as its gist. */
export interface UnknownItem extends ItemBase {
  type: string;
  /** Set when the type is one this PWA knows but the body isn't one it can read. */
  unreadable?: true;
}
