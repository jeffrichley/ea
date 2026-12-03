import type { ReactNode } from "react";
import styles from "./Toast.module.css";

export interface ToastProps {
  children: ReactNode;
  /** One follow-up, such as Undo. Needs `onAction`. */
  actionLabel?: string;
  onAction?: () => void;
}

/** A short confirmation that something happened. The page places and times it. */
export function Toast({ children, actionLabel, onAction }: ToastProps) {
  return (
    <div role="status" className={styles.toast}>
      <span>{children}</span>
      {actionLabel !== undefined && onAction !== undefined && (
        <button type="button" className={styles.action} onClick={onAction}>
          {actionLabel}
        </button>
      )}
    </div>
  );
}
