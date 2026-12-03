import type { ReactNode } from "react";
import { cx } from "../cx";
import styles from "./Badge.module.css";

export type BadgeTone = "neutral" | "accent" | "warning" | "success" | "danger";

export interface BadgeProps {
  /**
   * What the badge says about its thing: `accent` working or yours, `warning` waiting
   * on you, `success` done, `danger` failed or blocked, `neutral` anything else.
   */
  tone?: BadgeTone;
  /** `pill` is round, for a count or a state; `tag` is squared, for a label. */
  shape?: "tag" | "pill";
  children: ReactNode;
}

export function Badge({
  tone = "neutral",
  shape = "tag",
  children,
}: BadgeProps) {
  return (
    <span className={cx(styles.badge, styles[tone], styles[shape])}>
      {children}
    </span>
  );
}
