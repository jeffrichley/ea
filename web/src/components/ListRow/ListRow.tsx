import type { ReactNode } from "react";
import { cx } from "../cx";
import styles from "./ListRow.module.css";

export interface ListRowProps {
  title: ReactNode;
  subtitle?: ReactNode;
  /** Before the text: an AgentAvatar, usually. */
  leading?: ReactNode;
  /** After the text: a time, a Badge. */
  trailing?: ReactNode;
  /** Makes the row a button. */
  onClick?: () => void;
  /** The row that is open now; only for a row with `onClick`. */
  selected?: boolean;
}

export function ListRow({
  title,
  subtitle,
  leading,
  trailing,
  onClick,
  selected = false,
}: ListRowProps) {
  const inner = (
    <>
      {leading}
      <span className={styles.text}>
        <span className={styles.title}>{title}</span>
        {subtitle !== undefined && (
          <span className={styles.subtitle}>{subtitle}</span>
        )}
      </span>
      {trailing !== undefined && (
        <span className={styles.trailing}>{trailing}</span>
      )}
    </>
  );
  if (onClick === undefined) {
    return <div className={styles.row}>{inner}</div>;
  }
  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={selected || undefined}
      className={cx(
        styles.row,
        styles.interactive,
        selected && styles.selected,
      )}
    >
      {inner}
    </button>
  );
}
