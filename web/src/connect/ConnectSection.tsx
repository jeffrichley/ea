import { useEffect, useState } from "react";
import { getConnections, type AccountOut } from "../api/client";
import { Badge, type BadgeTone } from "../components/Badge/Badge";
import { Button } from "../components/Button/Button";
import { Card } from "../components/Card/Card";
import { SectionHeader } from "../components/SectionHeader/SectionHeader";
import styles from "./Connect.module.css";
import { useGoogleConnect } from "./ConnectSheet";

const tone: Record<string, BadgeTone> = {
  ok: "success",
  reconnect: "warning",
  unreachable: "neutral",
};

function standing(access: string, s: AccountOut["read"]): string | null {
  if (s === null) return null;
  return `${access}: ${s.state === "ok" ? "connected" : s.state}`;
}

/** Settings: the Google accounts connected, and the way to add or re-add one. */
export function ConnectSection() {
  const [accounts, setAccounts] = useState<AccountOut[] | null>(null);
  const [failed, setFailed] = useState(false);
  const { connect, sheet } = useGoogleConnect();

  useEffect(() => {
    const controller = new AbortController();
    getConnections(controller.signal).then(
      (connections) => {
        setAccounts(connections.accounts);
      },
      () => {
        if (!controller.signal.aborted) setFailed(true);
      },
    );
    return () => {
      controller.abort();
    };
  }, []);

  return (
    <Card as="section">
      <SectionHeader title="Google" />
      <p className={styles.hint}>
        Connect an account so mail, calendar and drive can work. Tokens stay in
        the vault; nothing here ever shows one.
      </p>
      <div className={styles.accounts}>
        {accounts?.map((a) => (
          <div key={a.account} className={styles.account}>
            <b>{a.account}</b>
            <span className={styles.note}>{a.email ?? "no email yet"}</span>
            {(["read", "act"] as const).map((access) => {
              const words = standing(access, a[access]);
              return words === null ? null : (
                <Badge
                  key={access}
                  tone={tone[a[access]?.state ?? "ok"] ?? "neutral"}
                  shape="pill"
                >
                  {words}
                </Badge>
              );
            })}
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                connect({
                  account: a.account,
                  access: null,
                  agents: null,
                  ask: null,
                });
              }}
            >
              Connect again
            </Button>
          </div>
        ))}
      </div>
      {failed ? (
        <p className={styles.error}>Couldn&rsquo;t read the accounts.</p>
      ) : null}
      <div className={styles.actions}>
        <Button
          onClick={() => {
            connect({ account: null, access: null, agents: null, ask: null });
          }}
        >
          Connect an account
        </Button>
      </div>
      {sheet}
    </Card>
  );
}
