import { useState } from "react";
import { grantSecret, revokeSecret } from "../../api/client";
import { Card } from "../../components/Card/Card";
import { SectionHeader } from "../../components/SectionHeader/SectionHeader";
import { Toast } from "../../components/Toast/Toast";
import { AddSecretForm } from "./AddSecretForm";
import { SecretList } from "./SecretList";
import { UsageLog } from "./UsageLog";
import { useSecrets } from "./useSecrets";
import styles from "./Secrets.module.css";

/** Settings -> Secrets: add one, change who may use each, read the usage log. */
export function SecretsSection() {
  const { secrets, agents, unreachable, refresh } = useSecrets();
  const [message, setMessage] = useState<string | null>(null);

  const change = (call: Promise<void>, failure: string) => {
    setMessage(null);
    call.then(refresh, () => {
      setMessage(failure);
    });
  };

  return (
    <>
      <Card as="section" aria-label="Secrets">
        <SectionHeader title="Secrets" />
        <p className={styles.note}>
          Agents use a secret through ea and never see its value. Only you can
          add one or change who may use it.
        </p>
        {unreachable ? (
          <p className={styles.note}>Couldn't load the secrets.</p>
        ) : null}
        {secrets ? (
          <SecretList
            secrets={secrets}
            agents={agents}
            onGrant={(secret, agent) => {
              change(
                grantSecret(secret, agent),
                "Couldn't grant that. Try again.",
              );
            }}
            onRevoke={(secret, agent) => {
              change(
                revokeSecret(secret, agent),
                "Couldn't remove that. Try again.",
              );
            }}
          />
        ) : null}
        <SectionHeader title="Add a secret" variant="label" />
        <AddSecretForm
          agents={agents}
          onAdded={() => {
            setMessage(null);
            refresh();
          }}
          onFailed={() => {
            setMessage(
              "Couldn't store the secret. Check the name and try again.",
            );
          }}
        />
      </Card>
      <Card as="section" aria-label="Secret usage">
        <SectionHeader title="Secret usage" />
        <UsageLog
          agents={agents}
          secrets={(secrets ?? []).map((s) => s.name)}
        />
      </Card>
      {message ? <Toast>{message}</Toast> : null}
    </>
  );
}
