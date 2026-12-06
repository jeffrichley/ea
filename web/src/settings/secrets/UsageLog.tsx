import { useEffect, useState } from "react";
import { listSecretUses, type UseOut } from "../../api/client";
import { Badge, type BadgeTone } from "../../components/Badge/Badge";
import { formatTime } from "./formatTime";
import styles from "./Secrets.module.css";

const tones: Record<string, BadgeTone> = {
  ok: "success",
  failed: "danger",
  ungranted: "warning",
  missing: "warning",
};

export interface UsageLogProps {
  agents: string[];
  secrets: string[];
}

function Filter({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: string[];
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <label className={styles.filter}>
      <span className={styles.legend}>{label}</span>
      <select
        className={styles.select}
        value={value}
        onChange={(event) => {
          onChange(event.target.value);
        }}
      >
        <option value="">All</option>
        {options.map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
    </label>
  );
}

/** Every use of a secret, newest first, narrowed by agent and secret. No values. */
export function UsageLog({ agents, secrets }: UsageLogProps) {
  const [agent, setAgent] = useState("");
  const [secret, setSecret] = useState("");
  const [uses, setUses] = useState<UseOut[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    listSecretUses(
      { ...(agent && { agent }), ...(secret && { secret }) },
      controller.signal,
    ).then(
      (found) => {
        setUses(found);
        setFailed(false);
      },
      () => {
        if (!controller.signal.aborted) setFailed(true);
      },
    );
    return () => {
      controller.abort();
    };
  }, [agent, secret]);

  return (
    <div className={styles.usage}>
      <div className={styles.filters}>
        <Filter
          label="Agent"
          options={agents}
          value={agent}
          onChange={setAgent}
        />
        <Filter
          label="Secret"
          options={secrets}
          value={secret}
          onChange={setSecret}
        />
      </div>
      {failed ? (
        <p className={styles.note}>Couldn't load the usage log.</p>
      ) : null}
      {uses?.length === 0 ? <p className={styles.note}>No uses yet.</p> : null}
      <ul className={styles.list} aria-label="Usage log">
        {[...(uses ?? [])].reverse().map((use, index) => (
          <li key={`${use.at}-${String(index)}`} className={styles.use}>
            <span>
              <span className={styles.name}>{use.agent}</span> used{" "}
              <span className={styles.name}>{use.secret}</span> for {use.verb}
            </span>
            <span className={styles.useMeta}>
              <Badge tone={tones[use.outcome] ?? "neutral"}>
                {use.outcome}
              </Badge>
              <span className={styles.note}>{formatTime(use.at)}</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
