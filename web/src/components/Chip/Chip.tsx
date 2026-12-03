import type { ButtonHTMLAttributes } from "react";
import { cx } from "../cx";
import styles from "./Chip.module.css";

export type ChipProps = ButtonHTMLAttributes<HTMLButtonElement>;

/** A suggestion to tap: an outlined pill that starts something. */
export function Chip({ type = "button", className, ...rest }: ChipProps) {
  return (
    <button type={type} className={cx(styles.chip, className)} {...rest} />
  );
}
