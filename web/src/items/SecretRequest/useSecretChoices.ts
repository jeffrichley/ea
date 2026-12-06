import { useEffect, useState } from "react";
import { listSecretAgents, listSecrets } from "../../api/client";
import type { SecretChoices } from "./SecretRequest";

const none: SecretChoices = { agents: [], secrets: [] };

/**
 * The agents and vault names a secret request can offer, fetched only while one is open
 * (`wanted`). If the daemon can't say, the card offers just its masked box.
 */
export function useSecretChoices(wanted: boolean): SecretChoices {
  const [choices, setChoices] = useState(none);
  useEffect(() => {
    if (!wanted) return;
    const ctrl = new AbortController();
    void Promise.all([
      listSecretAgents(ctrl.signal),
      listSecrets(ctrl.signal),
    ]).then(
      ([agents, secrets]) => {
        setChoices({ agents, secrets: secrets.map((s) => s.name) });
      },
      () => {
        // Aborted, or the vault is shut: the card keeps its plain form.
      },
    );
    return () => {
      ctrl.abort();
    };
  }, [wanted]);
  return choices;
}
