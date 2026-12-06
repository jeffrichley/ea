import type { SecretOut } from "../../api/client";
import { Badge } from "../../components/Badge/Badge";
import { Chip } from "../../components/Chip/Chip";
import { formatTime } from "./formatTime";
import styles from "./Secrets.module.css";

export interface SecretListProps {
  secrets: SecretOut[];
  agents: string[];
  onGrant: (secret: string, agent: string) => void;
  onRevoke: (secret: string, agent: string) => void;
}

/** Each secret with the agents it is granted to, and a tap to add or remove one. */
export function SecretList({
  secrets,
  agents,
  onGrant,
  onRevoke,
}: SecretListProps) {
  if (secrets.length === 0) {
    return <p className={styles.note}>No secrets stored yet.</p>;
  }
  return (
    <ul className={styles.list}>
      {secrets.map((secret) => (
        <li key={secret.name} className={styles.secret}>
          <div className={styles.head}>
            <span className={styles.name}>{secret.name}</span>
            {secret.stale ? (
              <Badge tone="warning">Unused for 90 days</Badge>
            ) : null}
          </div>
          <p className={styles.note}>
            {secret.last_used
              ? `Last used ${formatTime(secret.last_used)}`
              : "Never used"}
          </p>
          <div
            className={styles.chips}
            role="group"
            aria-label={`Grants of ${secret.name}`}
          >
            {secret.agents.length === 0 ? (
              <span className={styles.note}>Granted to no one.</span>
            ) : null}
            {secret.agents.map((agent) => (
              <Chip
                key={agent}
                aria-label={`Remove ${agent} from ${secret.name}`}
                onClick={() => {
                  onRevoke(secret.name, agent);
                }}
              >
                {agent} ×
              </Chip>
            ))}
            {agents
              .filter((agent) => !secret.agents.includes(agent))
              .map((agent) => (
                <Chip
                  key={agent}
                  aria-label={`Grant ${secret.name} to ${agent}`}
                  onClick={() => {
                    onGrant(secret.name, agent);
                  }}
                >
                  + {agent}
                </Chip>
              ))}
          </div>
        </li>
      ))}
    </ul>
  );
}
