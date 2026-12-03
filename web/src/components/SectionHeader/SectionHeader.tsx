import type { ReactNode } from "react";
import styles from "./SectionHeader.module.css";

type Aside =
  /** How many things the section holds. */
  | { count?: number | undefined; note?: never }
  /** A muted aside after the title, in place of a count: "since this morning". */
  | { note?: string | undefined; count?: never };

export type SectionHeaderProps = Aside & {
  title: string;
  /** One link or button at the far end: "Open Ledger". */
  action?: ReactNode;
  /**
   * `heading` titles a part of a page (h2). `label` is the small caps line that
   * groups a list, such as "Waiting on you" over threads (h3).
   */
  variant?: "heading" | "label";
};

export function SectionHeader({
  title,
  count,
  note,
  action,
  variant = "heading",
}: SectionHeaderProps) {
  const Tag = variant === "heading" ? "h2" : "h3";
  const aside =
    count !== undefined
      ? variant === "heading"
        ? `(${String(count)})`
        : String(count)
      : note;
  return (
    <div className={styles[variant]}>
      <Tag className={styles.title}>
        {title}
        {aside !== undefined && <span className={styles.aside}> {aside}</span>}
      </Tag>
      {action !== undefined && <div className={styles.action}>{action}</div>}
    </div>
  );
}
