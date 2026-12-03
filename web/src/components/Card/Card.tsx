import type { HTMLAttributes } from "react";
import styles from "./Card.module.css";

export interface CardProps extends HTMLAttributes<HTMLElement> {
  /** The one card that leads its list, lit with the accent. */
  lead?: boolean;
  /** `article` for a card that stands alone, `div` for one that is only a box. */
  as?: "article" | "section" | "div";
}

export function Card({
  lead = false,
  as: Tag = "div",
  className,
  ...rest
}: CardProps) {
  const classes = [styles.card, lead && styles.lead, className]
    .filter(Boolean)
    .join(" ");
  return <Tag className={classes} {...rest} />;
}
