import { useState, type SubmitEventHandler } from "react";
import { saveGoogleClient, type ConnectionsOut } from "../api/client";
import { Button } from "../components/Button/Button";
import { TextInput } from "../components/TextField/TextInput";
import styles from "./Connect.module.css";
import { redirectUri } from "./flow";

export interface ClientSetupProps {
  steps: ConnectionsOut["client_steps"];
  /** The vault's recovery key when saving the client made the vault, else null. */
  onSaved: (recoveryKey: string | null) => void;
}

/** Making Google's OAuth client, once: the steps to follow, then its id and secret. */
export function ClientSetup({ steps, onSaved }: ClientSetupProps) {
  const [clientId, setClientId] = useState("");
  const [secret, setSecret] = useState("");
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  const save: SubmitEventHandler<HTMLFormElement> = (event) => {
    event.preventDefault();
    setBusy(true);
    setFailed(false);
    saveGoogleClient(clientId.trim(), secret.trim()).then(
      (saved) => {
        setSecret("");
        onSaved(saved.recovery_key);
      },
      () => {
        setBusy(false);
        setFailed(true);
      },
    );
  };

  return (
    <>
      <p className={styles.hint}>
        ea needs its own Google client, made once in your Google account. Follow
        these steps, then paste what the last one shows. The address you open ea
        at, for the redirect step, is <b>{redirectUri()}</b>.
      </p>
      <ol className={styles.steps}>
        {steps.map((step) => (
          <li key={step.title} className={styles.step}>
            <p className={styles.stepTitle}>{step.title}</p>
            {step.lines.map((line) => (
              <p key={line}>{line.trim()}</p>
            ))}
          </li>
        ))}
      </ol>
      <form className={styles.form} onSubmit={save}>
        <TextInput
          label="Client ID"
          autoComplete="off"
          spellCheck={false}
          value={clientId}
          onChange={(event) => {
            setClientId(event.target.value);
          }}
        />
        <TextInput
          label="Client secret"
          type="password"
          autoComplete="off"
          spellCheck={false}
          value={secret}
          hint="Goes straight to the vault."
          onChange={(event) => {
            setSecret(event.target.value);
          }}
        />
        {failed ? (
          <p className={styles.error} role="alert">
            Couldn&rsquo;t save it. Check both and try again.
          </p>
        ) : null}
        <div className={styles.actions}>
          <Button
            type="submit"
            disabled={busy || clientId.trim() === "" || secret.trim() === ""}
          >
            Save client
          </Button>
        </div>
      </form>
    </>
  );
}
