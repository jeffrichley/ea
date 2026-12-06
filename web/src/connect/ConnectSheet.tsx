import {
  useEffect,
  useState,
  type ReactNode,
  type SubmitEventHandler,
} from "react";
import {
  getConnections,
  listSecretAgents,
  type ConnectionsOut,
} from "../api/client";
import { Button } from "../components/Button/Button";
import { Checkbox } from "../components/Checkbox/Checkbox";
import { Sheet } from "../components/Sheet/Sheet";
import { TextInput } from "../components/TextField/TextInput";
import type { SecretRequestItem } from "../items/types";
import { ClientSetup } from "./ClientSetup";
import { RecoveryKey } from "./RecoveryKey";
import { ConsentRefused, redirectUri, startConsent, type AskRef } from "./flow";
import styles from "./Connect.module.css";

/** What to connect. A field left null is the principal's to choose in the sheet. */
export interface ConnectRequest {
  account: string | null;
  access: "read" | "act" | null;
  agents: string[] | null;
  /** The secret request this answers once connected. */
  ask: AskRef | null;
}

/** The request a secret request's Connect button makes: its account, for its agent only. */
export function requestFor(
  item: SecretRequestItem,
  ask: AskRef,
): ConnectRequest | null {
  if (item.method.kind !== "connect") return null;
  return {
    account: item.method.account,
    access: item.method.access,
    agents: [item.agent_id],
    ask,
  };
}

type Stage =
  | { kind: "loading" }
  | { kind: "unreachable" }
  | { kind: "client"; steps: ConnectionsOut["client_steps"] }
  | { kind: "key"; key: string }
  | { kind: "ready" };

const ACCOUNT = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

function Consent({
  request,
  homes,
}: {
  request: ConnectRequest;
  /** The agents with a home: the ones a connection can be granted to. */
  homes: string[];
}) {
  const [account, setAccount] = useState(request.account ?? "me");
  const [act, setAct] = useState(false);
  const [agents, setAgents] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const access = request.access ?? (act ? "act" : "read");
  const valid = ACCOUNT.test(account);

  const go: SubmitEventHandler<HTMLFormElement> = (event) => {
    event.preventDefault();
    setBusy(true);
    setFailed(null);
    startConsent({
      account,
      access,
      agents: request.agents ?? agents,
      ask: request.ask,
    }).catch((error: unknown) => {
      setBusy(false);
      setFailed(
        error instanceof ConsentRefused
          ? error.message
          : "Couldn\u2019t start. Check the account name and try again.",
      );
    });
  };

  return (
    <form className={styles.form} onSubmit={go}>
      {request.account === null ? (
        <TextInput
          label="Account name"
          autoComplete="off"
          spellCheck={false}
          value={account}
          error={valid ? undefined : "Lower-case letters, digits and - only."}
          hint="What agents call this account: me, work."
          onChange={(event) => {
            setAccount(event.target.value);
          }}
        />
      ) : (
        <p className={styles.note}>
          Account <b>{account}</b>, {access === "act" ? "to act" : "to read"}.
        </p>
      )}
      {request.access === null ? (
        <Checkbox
          label="Let agents act too: send mail, edit events, add files"
          checked={act}
          onChange={setAct}
        />
      ) : null}
      {request.agents === null ? (
        <div className={styles.agents} role="group" aria-label="Agents">
          <p className={styles.note}>Which agents may use it (none is fine):</p>
          {homes.map((agent) => (
            <Checkbox
              key={agent}
              label={agent}
              checked={agents.includes(agent)}
              onChange={(on) => {
                setAgents(
                  on ? [...agents, agent] : agents.filter((id) => id !== agent),
                );
              }}
            />
          ))}
        </div>
      ) : null}
      <p className={styles.note}>
        Google must accept <b>{redirectUri()}</b> as a redirect address for the
        client. Tick every box on Google&rsquo;s screen.
      </p>
      {failed !== null ? (
        <p className={styles.error} role="alert">
          {failed}
        </p>
      ) : null}
      <div className={styles.actions}>
        <Button type="submit" disabled={busy || !valid}>
          Continue to Google
        </Button>
      </div>
    </form>
  );
}

function Body({ request }: { request: ConnectRequest }) {
  const [stage, setStage] = useState<Stage>({ kind: "loading" });
  const [homes, setHomes] = useState<string[]>([]);

  useEffect(() => {
    const controller = new AbortController();
    if (request.agents === null) {
      listSecretAgents(controller.signal).then(setHomes, () => undefined);
    }
    getConnections(controller.signal).then(
      (connections) => {
        setStage(
          connections.client
            ? { kind: "ready" }
            : { kind: "client", steps: connections.client_steps },
        );
      },
      () => {
        if (!controller.signal.aborted) setStage({ kind: "unreachable" });
      },
    );
    return () => {
      controller.abort();
    };
  }, [request.agents]);

  switch (stage.kind) {
    case "loading":
      return <p className={styles.note}>Looking…</p>;
    case "unreachable":
      return (
        <p className={styles.error} role="alert">
          Couldn&rsquo;t reach the daemon. Try again.
        </p>
      );
    case "client":
      return (
        <ClientSetup
          steps={stage.steps}
          onSaved={(key) => {
            setStage(key === null ? { kind: "ready" } : { kind: "key", key });
          }}
        />
      );
    case "key":
      return (
        <RecoveryKey
          recoveryKey={stage.key}
          cause="Saving the client"
          onSaved={() => {
            setStage({ kind: "ready" });
          }}
        />
      );
    case "ready":
      return <Consent request={request} homes={homes} />;
  }
}

export interface ConnectSheetProps {
  request: ConnectRequest | null;
  onClose: () => void;
}

/** The panel that connects a Google account: the client once, then one consent. */
export function ConnectSheet({ request, onClose }: ConnectSheetProps) {
  return (
    <Sheet open={request !== null} onClose={onClose} title="Connect Google">
      {request === null ? null : <Body request={request} />}
    </Sheet>
  );
}

/** The sheet, and the function that opens it for one request. */
export function useGoogleConnect(): {
  connect: (request: ConnectRequest) => void;
  sheet: ReactNode;
} {
  const [request, setRequest] = useState<ConnectRequest | null>(null);
  return {
    connect: setRequest,
    sheet: (
      <ConnectSheet
        request={request}
        onClose={() => {
          setRequest(null);
        }}
      />
    ),
  };
}
