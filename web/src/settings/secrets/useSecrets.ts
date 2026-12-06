import { useCallback, useEffect, useState } from "react";
import {
  listSecretAgents,
  listSecrets,
  type SecretOut,
} from "../../api/client";

export interface SecretsState {
  /** Null until the first answer. */
  secrets: SecretOut[] | null;
  /** Every agent a secret can be granted to. */
  agents: string[];
  /** Whether the daemon couldn't be reached (or refused) on the last try. */
  unreachable: boolean;
  /** Loads the list again, after a change. */
  refresh: () => void;
}

/** The secrets (names, grants, last use, flag) and the agents they can go to. */
export function useSecrets(): SecretsState {
  const [secrets, setSecrets] = useState<SecretOut[] | null>(null);
  const [agents, setAgents] = useState<string[]>([]);
  const [unreachable, setUnreachable] = useState(false);
  const [round, setRound] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([
      listSecrets(controller.signal),
      listSecretAgents(controller.signal),
    ]).then(
      ([found, homes]) => {
        setSecrets(found);
        setAgents(homes);
        setUnreachable(false);
      },
      () => {
        if (!controller.signal.aborted) setUnreachable(true);
      },
    );
    return () => {
      controller.abort();
    };
  }, [round]);

  const refresh = useCallback(() => {
    setRound((n) => n + 1);
  }, []);
  return { secrets, agents, unreachable, refresh };
}
