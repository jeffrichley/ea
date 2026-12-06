import { Badge, type BadgeTone } from "../../components/Badge/Badge";
import { Button } from "../../components/Button/Button";
import { Switch } from "../../components/Switch/Switch";
import styles from "./Features.module.css";

export interface FeatureRowProps {
  name: string;
  state: "off" | "pending" | "on";
  /** The step still to do while `pending`. */
  missing?: string | null;
  busy?: boolean;
  onToggle: (on: boolean) => void;
  /** Asks the daemon to look again at a pending connection. */
  onRecheck: () => void;
}

const tone: Record<FeatureRowProps["state"], BadgeTone> = {
  off: "neutral",
  pending: "warning",
  on: "success",
};

const words: Record<FeatureRowProps["state"], string> = {
  off: "Off",
  pending: "Needs a step",
  on: "On",
};

/** One feature: its switch, where it stands and, while pending, what to do next. */
export function FeatureRow({
  name,
  state,
  missing,
  busy = false,
  onToggle,
  onRecheck,
}: FeatureRowProps) {
  return (
    <div className={styles.feature}>
      <Switch
        label={name}
        checked={state !== "off"}
        disabled={busy}
        onChange={onToggle}
      />
      <div className={styles.status}>
        <Badge tone={tone[state]} shape="pill">
          {words[state]}
        </Badge>
      </div>
      {state === "pending" ? (
        <div
          className={styles.step}
          role="group"
          aria-label={`${name} next step`}
        >
          <p className={styles.note}>
            {missing ?? "Finish connecting it, then check again."}
          </p>
          <Button variant="ghost" size="sm" disabled={busy} onClick={onRecheck}>
            Check again
          </Button>
        </div>
      ) : null}
    </div>
  );
}
