import type { ReactNode } from "react";
import styles from "./Toast.module.css";

/** One follow-up, such as Undo: its label and its handler come together or not at all. */
export type ToastProps = { children: ReactNode } & (
  | { actionLabel: string; onAction: () => void }
  | { actionLabel?: never; onAction?: never }
);

/** A short confirmation that something happened. The page places and times it. */
export function Toast({ children, actionLabel, onAction }: ToastProps) {
  return (
    <div role="status" className={styles.toast}>
      <span>{children}</span>
      {actionLabel !== undefined && (
        <button type="button" className={styles.action} onClick={onAction}>
          {actionLabel}
        </button>
      )}
    </div>
  );
}
