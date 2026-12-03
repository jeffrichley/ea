import { useState, type ReactNode } from "react";
import { Badge } from "../../components/Badge/Badge";
import { Button } from "../../components/Button/Button";
import { Checkbox } from "../../components/Checkbox/Checkbox";
import { TextArea } from "../../components/TextField/TextArea";
import { useAgent } from "../agents";
import {
  CardActions,
  CardNote,
  CardOutcome,
  ItemCard,
} from "../ItemCard/ItemCard";
import { clockTime, dayTime } from "../time";
import type { ApprovalAnswer, ApprovalRequestItem, WaitReason } from "../types";
import styles from "./ApprovalRequest.module.css";

/** The principal's answer, before the daemon stamps who, when and from where. */
export type ApprovalDecision =
  | {
      decision: "approved";
      edited_payload: string | null;
      standing_rule_scope: string | null;
    }
  | { decision: "declined" };

export interface ApprovalRequestProps {
  item: ApprovalRequestItem;
  onAnswer?: (decision: ApprovalDecision) => void;
}

function waitedBecause(reason: WaitReason, agentName: string): ReactNode {
  switch (reason.kind) {
    case "level":
      return (
        <>
          It waited because of your approval level, <b>{reason.level}</b>.
        </>
      );
    case "rule":
      return (
        <>
          It waited because of your rule <b>“{reason.rule}”</b>.
        </>
      );
    case "in_training":
      return (
        <>
          It waited because <b>{agentName} is still in training</b> for this.
        </>
      );
    case "no_rule":
      return (
        <>
          It waited because <b>no rule covers it yet</b>.
        </>
      );
  }
}

function Outcome({
  answer,
  agentName,
}: {
  answer: ApprovalAnswer;
  agentName: string;
}) {
  const at = clockTime(answer.at);
  if (answer.decision === "declined") {
    return <CardOutcome tone="danger">You declined · {at}</CardOutcome>;
  }
  return (
    <>
      <CardOutcome tone="success">
        {answer.edited_payload === null
          ? "You approved"
          : "You edited and approved"}{" "}
        · {at}
      </CardOutcome>
      {answer.standing_rule_scope !== null && (
        <CardNote>
          {agentName} can do this on its own next time:{" "}
          <b>{answer.standing_rule_scope}</b>
        </CardNote>
      )}
    </>
  );
}

/**
 * An agent asking to take one exact action. The principal approves, declines, or
 * edits the text it sends and approves the edit; "On its own next time" saves the
 * agent's proposed scope as a standing rule.
 */
export function ApprovalRequest({ item, onAnswer }: ApprovalRequestProps) {
  const agent = useAgent(item.agent_id);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(item.action.payload ?? "");
  const [onItsOwn, setOnItsOwn] = useState(false);
  const { action, answer } = item;
  const open = item.state === "open" || item.state === "overdue";
  const sent = answer?.decision === "approved" ? answer.edited_payload : null;
  const payload = sent ?? action.payload;
  const scope = onItsOwn ? item.proposed_rule_scope : null;

  const approve = (edited: string | null) => {
    onAnswer?.({
      decision: "approved",
      edited_payload: edited,
      standing_rule_scope: scope,
    });
  };

  return (
    <ItemCard
      agentId={item.agent_id}
      postedAt={item.posted_at}
      settled={!open}
      title={action.summary}
      badges={
        <>
          <Badge>Needs your OK</Badge>
          {action.acts_as === "you" ? (
            <Badge tone="accent">As you</Badge>
          ) : (
            <Badge tone="warning">As {agent.name}</Badge>
          )}
          {item.state === "overdue" && <Badge tone="danger">Overdue</Badge>}
          {item.state === "open" && item.needed_by !== null && (
            <Badge>Needed by {dayTime(item.needed_by)}</Badge>
          )}
        </>
      }
    >
      <CardNote>{waitedBecause(item.waited_because, agent.name)}</CardNote>
      <blockquote className={styles.why}>
        <span className={styles.whyBy}>{agent.name}:</span> {item.why}
      </blockquote>
      {editing ? (
        <TextArea
          label="What it sends"
          value={draft}
          rows={4}
          onChange={(event) => {
            setDraft(event.target.value);
          }}
        />
      ) : (
        payload !== null && (
          <figure className={styles.payload}>
            <figcaption className={styles.payloadLabel}>
              What it sends to {action.target}
            </figcaption>
            <p className={styles.payloadText}>{payload}</p>
          </figure>
        )
      )}
      {open && (
        <CardActions>
          {editing ? (
            <>
              <Button
                onClick={() => {
                  approve(draft === action.payload ? null : draft);
                }}
              >
                Approve edited
              </Button>
              <Button
                variant="ghost"
                onClick={() => {
                  setEditing(false);
                  setDraft(action.payload ?? "");
                }}
              >
                Cancel
              </Button>
            </>
          ) : (
            <>
              <Button
                onClick={() => {
                  approve(null);
                }}
              >
                Approve
              </Button>
              {action.payload !== null && action.payload_editable && (
                <Button
                  variant="ghost"
                  onClick={() => {
                    setEditing(true);
                  }}
                >
                  Edit
                </Button>
              )}
              <Button
                variant="ghost"
                onClick={() => {
                  onAnswer?.({ decision: "declined" });
                }}
              >
                Decline
              </Button>
            </>
          )}
          {item.proposed_rule_scope !== null && (
            <span className={styles.onItsOwn}>
              <Checkbox
                label="On its own next time"
                checked={onItsOwn}
                onChange={setOnItsOwn}
              />
              <small className={styles.scope}>{item.proposed_rule_scope}</small>
            </span>
          )}
        </CardActions>
      )}
      {answer !== null && <Outcome answer={answer} agentName={agent.name} />}
      {item.state === "withdrawn" && (
        <CardOutcome tone="neutral">Withdrawn by {agent.name}</CardOutcome>
      )}
    </ItemCard>
  );
}
