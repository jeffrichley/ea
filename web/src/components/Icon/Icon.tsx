import type { ReactNode } from "react";
import { cx } from "../cx";
import styles from "./Icon.module.css";

// Line icons drawn on a 24px grid, from prototype round 4.
const paths = {
  spark: (
    <path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6" />
  ),
  shop: (
    <>
      <path d="M4 9h16l-1.5-5h-13z" />
      <path d="M5 9v11h14V9" />
      <path d="M9 20v-6h6v6" />
    </>
  ),
  book: (
    <>
      <path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z" />
      <path d="M4 19V5" />
      <path d="M9 7h6" />
    </>
  ),
  home: (
    <>
      <path d="M3 11 12 4l9 7" />
      <path d="M5 10v10h14V10" />
    </>
  ),
  coin: (
    <>
      <circle cx="12" cy="12" r="8" />
      <path d="M14.5 9.5c-.6-.9-1.5-1.3-2.5-1.3-1.5 0-2.6.8-2.6 2s1 1.6 2.6 1.9 2.6.8 2.6 2-1.1 2-2.6 2c-1.1 0-2.1-.5-2.6-1.4M12 6.5v1.7M12 15.8v1.7" />
    </>
  ),
  chat: <path d="M4 5h16v11H8l-4 4z" />,
  ledger: (
    <>
      <path d="M5 4h14v16H5z" />
      <path d="M9 9h6M9 13h6M9 17h3" />
    </>
  ),
  memory: (
    <>
      <path d="M12 3a6 6 0 0 0-6 6c0 2.4 1.3 3.6 2 5v3h8v-3c.7-1.4 2-2.6 2-5a6 6 0 0 0-6-6z" />
      <path d="M9 21h6" />
    </>
  ),
  mic: (
    <>
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
    </>
  ),
  arrow: <path d="M5 12h14M13 6l6 6-6 6" />,
  plus: <path d="M12 5v14M5 12h14" />,
  clip: (
    <path d="M20 11.5 12 19.5a5 5 0 0 1-7-7l8-8a3.3 3.3 0 0 1 4.7 4.7L9.8 17a1.7 1.7 0 0 1-2.4-2.4L15 7" />
  ),
  close: <path d="M6 6l12 12M18 6 6 18" />,
  stop: <rect x="7" y="7" width="10" height="10" rx="2" />,
  settings: (
    <>
      <path d="M4 7h9M17 7h3M4 17h3M11 17h9" />
      <circle cx="15" cy="7" r="2" />
      <circle cx="9" cy="17" r="2" />
    </>
  ),
} satisfies Record<string, ReactNode>;

export type IconName = keyof typeof paths;
export const iconNames = Object.keys(paths) as IconName[];

export interface IconProps {
  name: IconName;
  /** Names the icon for a screen reader. Leave it out when text beside it says the same. */
  label?: string;
  size?: "md" | "lg";
  className?: string | undefined;
}

export function Icon({ name, label, size = "md", className }: IconProps) {
  const classes = cx(styles.icon, styles[size], className);
  return (
    <svg
      className={classes}
      viewBox="0 0 24 24"
      {...(label === undefined
        ? { "aria-hidden": true }
        : { role: "img", "aria-label": label })}
    >
      {paths[name]}
    </svg>
  );
}
