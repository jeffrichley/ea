import { useState } from "react";
import { Badge } from "../../components/Badge/Badge";
import { Button } from "../../components/Button/Button";
import { ChoiceGroup } from "../../components/ChoiceGroup/ChoiceGroup";
import { TextArea } from "../../components/TextField/TextArea";
import { useAgent } from "../agents";
import {
  CardActions,
  CardOutcome,
  CardWithdrawn,
  ItemCard,
} from "../ItemCard/ItemCard";
import { clockTime } from "../time";
import {
  isOpen,
  type ChoiceItem as ChoiceItemData,
  type ChoiceOption,
} from "../types";
import styles from "./ChoiceItem.module.css";

/** The principal's pick, before the daemon stamps who, when and from where. */
export type ChoiceDecision = { option_id: string } | { something_else: string };

export interface ChoiceItemProps {
  item: ChoiceItemData;
  onAnswer?: (decision: ChoiceDecision) => void;
}

function detail(
  option: ChoiceOption,
  recommended: boolean,
): string | undefined {
  const parts = [recommended && "Recommended", option.detail].filter(
    (part): part is string => typeof part === "string",
  );
  return parts.length === 0 ? undefined : parts.join(" · ");
}

/**
 * An agent asking the principal to pick one of a few options, its recommendation
 * picked to start with. "Something else" sends a typed answer to the holder instead.
 */
export function ChoiceItem({ item, onAnswer }: ChoiceItemProps) {
  const agent = useAgent(item.agent_id);
  const [picked, setPicked] = useState(item.recommended_option_id);
  const [typing, setTyping] = useState(false);
  const [text, setText] = useState("");
  const { answer } = item;
  const open = isOpen(item.state);
  const chosen =
    answer !== null && "option_id" in answer ? answer.option_id : null;
  const options = item.options.map((option) => {
    const line = detail(option, option.id === item.recommended_option_id);
    return {
      value: option.id,
      label: option.label,
      ...(line === undefined ? {} : { detail: line }),
    };
  });

  return (
    <ItemCard
      agentId={item.agent_id}
      postedAt={item.posted_at}
      settled={!open}
      title={item.question}
      badges={
        <>
          <Badge tone="success">Your call</Badge>
          {item.state === "overdue" && <Badge tone="danger">Overdue</Badge>}
        </>
      }
    >
      {open && !typing && (
        <ChoiceGroup
          label={item.question}
          options={options}
          value={picked}
          onChange={setPicked}
        />
      )}
      {open && typing && (
        <TextArea
          label={`Something else, for ${agent.name}`}
          value={text}
          onChange={(event) => {
            setText(event.target.value);
          }}
        />
      )}
      {!open && (
        <ul className={styles.settled}>
          {item.options.map((option) => (
            <li
              key={option.id}
              className={option.id === chosen ? styles.chosen : undefined}
            >
              {option.label}
              {option.id === chosen && (
                <>
                  {" "}
                  <Badge tone="success">Chosen</Badge>
                </>
              )}
            </li>
          ))}
        </ul>
      )}
      {open && (
        <CardActions>
          {typing ? (
            <>
              <Button
                disabled={text.trim() === ""}
                onClick={() => {
                  onAnswer?.({ something_else: text.trim() });
                }}
              >
                Send
              </Button>
              <Button
                variant="ghost"
                onClick={() => {
                  setTyping(false);
                }}
              >
                Back to the options
              </Button>
            </>
          ) : (
            <>
              <Button
                onClick={() => {
                  onAnswer?.({ option_id: picked });
                }}
              >
                Choose
              </Button>
              {item.allow_something_else && (
                <Button
                  variant="ghost"
                  onClick={() => {
                    setTyping(true);
                  }}
                >
                  Something else…
                </Button>
              )}
            </>
          )}
        </CardActions>
      )}
      {answer !== null && (
        <CardOutcome tone="success">
          {"option_id" in answer
            ? `You chose ${item.options.find((o) => o.id === answer.option_id)?.label ?? answer.option_id}`
            : `You answered: “${answer.something_else}”`}{" "}
          · {clockTime(answer.at)}
        </CardOutcome>
      )}
      {item.state === "withdrawn" && <CardWithdrawn by={agent.name} />}
    </ItemCard>
  );
}
