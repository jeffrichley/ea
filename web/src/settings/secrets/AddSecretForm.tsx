import { useState, type SyntheticEvent } from "react";
import { addSecret } from "../../api/client";
import { Button } from "../../components/Button/Button";
import { Checkbox } from "../../components/Checkbox/Checkbox";
import { TextInput } from "../../components/TextField/TextInput";
import { RecoveryKey } from "../../connect/RecoveryKey";
import styles from "./Secrets.module.css";

export interface AddSecretFormProps {
  agents: string[];
  /** Called once the daemon has stored the secret. */
  onAdded: () => void;
  /** Called when the daemon refused or couldn't be reached. */
  onFailed: () => void;
}

/** Adds a secret: its name, its value in a masked box, and the agents that may use it. */
export function AddSecretForm({
  agents,
  onAdded,
  onFailed,
}: AddSecretFormProps) {
  const [name, setName] = useState("");
  const [value, setValue] = useState("");
  const [chosen, setChosen] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [recoveryKey, setRecoveryKey] = useState<string | null>(null);

  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    setBusy(true);
    addSecret({ name: name.trim(), value, agents: chosen }).then(
      (stored) => {
        setBusy(false);
        setName("");
        setValue("");
        setChosen([]);
        setRecoveryKey(stored.recovery_key);
        onAdded();
      },
      () => {
        setBusy(false);
        onFailed();
      },
    );
  };

  const toggle = (agent: string, on: boolean) => {
    setChosen(on ? [...chosen, agent] : chosen.filter((a) => a !== agent));
  };

  if (recoveryKey !== null) {
    return (
      <RecoveryKey
        recoveryKey={recoveryKey}
        cause="Storing this secret"
        onSaved={() => {
          setRecoveryKey(null);
        }}
      />
    );
  }

  return (
    <form className={styles.form} onSubmit={submit}>
      <TextInput
        label="Secret name"
        hint="Lowercase letters, digits, dots, dashes: mail-pepper"
        value={name}
        pattern="[a-z0-9][a-z0-9._\-]*"
        maxLength={64}
        autoComplete="off"
        autoCapitalize="none"
        required
        onChange={(event) => {
          setName(event.target.value);
        }}
      />
      <TextInput
        label="Secret value"
        type="password"
        value={value}
        autoComplete="off"
        required
        onChange={(event) => {
          setValue(event.target.value);
        }}
      />
      <fieldset className={styles.agents}>
        <legend className={styles.legend}>Agents that may use it</legend>
        {agents.length === 0 ? (
          <p className={styles.note}>No agents yet.</p>
        ) : (
          agents.map((agent) => (
            <Checkbox
              key={agent}
              label={agent}
              checked={chosen.includes(agent)}
              onChange={(on) => {
                toggle(agent, on);
              }}
            />
          ))
        )}
      </fieldset>
      <Button type="submit" disabled={busy}>
        Store secret
      </Button>
    </form>
  );
}
