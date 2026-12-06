import { useState } from "react";
import { Badge } from "../../components/Badge/Badge";
import { Button } from "../../components/Button/Button";
import { Checkbox } from "../../components/Checkbox/Checkbox";
import { SegmentedControl } from "../../components/SegmentedControl/SegmentedControl";
import { Select } from "../../components/TextField/Select";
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

/** What a secret request can widen to and link: never a value. */
export interface SecretChoices {
  agents: readonly string[];
  secrets: readonly string[];
}

export interface SecretRequestProps {
  item: SecretRequestItem;
  /** The typed value, for the vault, and the other agents to grant it to. The item never holds it. */
  onSupply?: (value: string, alsoGrant: string[]) => void;
  /** A secret already in the vault, and the other agents to grant it to. No value is involved. */
  onLink?: (secret: string, alsoGrant: string[]) => void;
  /** Every agent a secret can go to; the asking one is left out of the choices. */
  agents?: readonly string[];
  /** The names of the secrets already in the vault. */
  vaultSecrets?: readonly string[];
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

function AgentBox({
  id,
  checked,
  onChange,
}: {
  id: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <Checkbox label={useAgent(id).name} checked={checked} onChange={onChange} />
  );
}

/**
 * An agent asking for a key or a connection it lacks. The value goes straight to the
 * vault, granted to that agent, and to any others the principal ticks: it is never kept here once handed over.
 */
export function SecretRequest({
  item,
  onSupply,
  onLink,
  agents = [],
  vaultSecrets = [],
  onConnect,
  onDecline,
}: SecretRequestProps) {
  const agent = useAgent(item.agent_id);
  const [value, setValue] = useState("");
  const [how, setHow] = useState<"type" | "link">("type");
  const [linked, setLinked] = useState("");
  const [alsoGrant, setAlsoGrant] = useState<string[]>([]);
  const others = agents.filter((id) => id !== item.agent_id);
  const linking = how === "link" && vaultSecrets.length > 0;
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
            if (linking) {
              onLink?.(linked, alsoGrant);
              setLinked("");
            } else {
              onSupply?.(value, alsoGrant);
              setValue("");
            }
          }}
        >
          {vaultSecrets.length > 0 && (
            <SegmentedControl
              label="Where the secret comes from"
              options={[
                { value: "type", label: "Type it" },
                { value: "link", label: "Use one in the vault" },
              ]}
              value={how}
              onChange={setHow}
            />
          )}
          {linking ? (
            <Select
              label="Secret in the vault"
              value={linked}
              hint={`${agent.name} is allowed to use it. Its value is never shown or copied.`}
              onChange={(event) => {
                setLinked(event.target.value);
              }}
            >
              <option value="">Pick one</option>
              {vaultSecrets.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </Select>
          ) : (
            <TextInput
              label={item.name}
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={value}
              hint={`Goes straight to the vault. It never shows in this thread.`}
              onChange={(event) => {
                setValue(event.target.value);
              }}
            />
          )}
          {others.length > 0 && (
            <fieldset className={styles.share}>
              <legend className={styles.legend}>
                Also let these agents use it
              </legend>
              {others.map((id) => (
                <AgentBox
                  key={id}
                  id={id}
                  checked={alsoGrant.includes(id)}
                  onChange={(on) => {
                    setAlsoGrant(
                      on
                        ? [...alsoGrant, id]
                        : alsoGrant.filter((other) => other !== id),
                    );
                  }}
                />
              ))}
            </fieldset>
          )}
          {item.help_url !== null && !linking && (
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
            <Button
              type="submit"
              disabled={linking ? linked === "" : value === ""}
            >
              {linking ? "Link it" : "Save to vault"}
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
