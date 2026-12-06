import { useState } from "react";
import { Badge } from "../../components/Badge/Badge";
import { Button } from "../../components/Button/Button";
import { TextInput } from "../../components/TextField/TextInput";
import { useAgent } from "../agents";
import {
  CardActions,
  CardNote,
  CardOutcome,
  CardQuote,
  ItemCard,
} from "../ItemCard/ItemCard";
import { clockTime } from "../time";
import type { SecretRequestItem } from "../types";
import styles from "./SecretRequest.module.css";

export interface SecretRequestProps {
  item: SecretRequestItem;
  /** The typed value, for the vault. The item never holds it. */
  onSupply?: (value: string) => void;
  /** Starts the provider's OAuth flow. */
  onConnect?: () => void;
  onDecline?: () => void;
}

function outcome(item: SecretRequestItem): string | null {
  if (item.state === "withdrawn") return "The agent withdrew this request";
  if (item.answer === null) return null;
  const at = clockTime(item.answer.at);
  switch (item.answer.how) {
    case "supplied":
      return `You added it to the vault · ${at}`;
    case "linked":
      return `You linked a secret already in the vault · ${at}`;
    case "connected":
      return `You connected ${item.method.kind === "connect" ? item.method.provider : item.name} · ${at}`;
    case "declined":
      return `You declined · ${at}`;
  }
}

/**
 * An agent asking for a key or a connection it lacks. The value goes straight to the
 * vault, granted to that agent only: it is never kept here once handed over.
 */
export function SecretRequest({
  item,
  onSupply,
  onConnect,
  onDecline,
}: SecretRequestProps) {
  const agent = useAgent(item.agent_id);
  const [value, setValue] = useState("");
  const open = item.state === "open";
  const ended = outcome(item);

  return (
    <ItemCard
      agentId={item.agent_id}
      postedAt={item.posted_at}
      settled={!open}
      title={
        item.method.kind === "connect"
          ? `${agent.name} needs ${item.method.provider} connected`
          : `${agent.name} needs a secret`
      }
      badges={
        <>
          <Badge>Needs a secret</Badge>
          {item.act && <Badge tone="warning">Lets it act</Badge>}
        </>
      }
    >
      <CardNote>
        It unlocks <b>{item.unlocks}</b>.
      </CardNote>
      <CardQuote by={agent.name}>{item.why}</CardQuote>
      {open && item.method.kind === "paste" && (
        <form
          className={styles.form}
          onSubmit={(event) => {
            event.preventDefault();
            onSupply?.(value);
            setValue("");
          }}
        >
          <TextInput
            label={item.name}
            type="password"
            autoComplete="off"
            spellCheck={false}
            value={value}
            hint={`Goes straight to the vault, for ${agent.name} only. It never shows in this thread.`}
            onChange={(event) => {
              setValue(event.target.value);
            }}
          />
          {item.help_url !== null && (
            <a
              className={styles.help}
              href={item.help_url}
              target="_blank"
              rel="noopener noreferrer"
            >
              Where to find it <span aria-hidden="true">↗</span>
            </a>
          )}
          <CardActions>
            <Button type="submit" disabled={value === ""}>
              Save to vault
            </Button>
            <Button variant="ghost" onClick={onDecline}>
              Decline
            </Button>
          </CardActions>
        </form>
      )}
      {open && item.method.kind === "connect" && (
        <CardActions>
          <Button onClick={onConnect}>Connect {item.method.provider}</Button>
          <Button variant="ghost" onClick={onDecline}>
            Decline
          </Button>
        </CardActions>
      )}
      {ended !== null && (
        <CardOutcome tone={item.state === "declined" ? "danger" : "success"}>
          {ended}
        </CardOutcome>
      )}
    </ItemCard>
  );
}
