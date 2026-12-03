import type { CSSProperties } from "react";
import styles from "./ProgressBar.module.css";

export interface ProgressBarProps {
  /** Names the bar for a screen reader. */
  label: string;
  /** Percent done, 0 to 100; anything outside is clamped. */
  value: number;
}

export function ProgressBar({ label, value }: ProgressBarProps) {
  const percent = Math.min(100, Math.max(0, Math.round(value)));
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent}
      className={styles.track}
    >
      <span
        className={styles.fill}
        style={{ "--percent": `${String(percent)}%` } as CSSProperties}
      />
    </div>
  );
}
