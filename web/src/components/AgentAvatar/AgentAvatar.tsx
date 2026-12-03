import type { CSSProperties } from "react";
import { Icon, type IconName } from "../Icon/Icon";
import { cx } from "../cx";
import styles from "./AgentAvatar.module.css";

export type AgentPalette = "violet" | "coral" | "teal" | "lime" | "gold";
export type AgentStatus = "idle" | "busy" | "none";

export interface AgentAvatarProps {
  /** The agent's name, read out in place of the orb. */
  name: string;
  icon: IconName;
  palette: AgentPalette;
  /** `idle` green dot, `busy` pulsing amber, `none` no dot. */
  status?: AgentStatus;
  size?: "xs" | "sm" | "md" | "lg";
}

export function AgentAvatar({
  name,
  icon,
  palette,
  status = "none",
  size = "md",
}: AgentAvatarProps) {
  const colours = {
    "--orb-1": `var(--agent-${palette}-1)`,
    "--orb-2": `var(--agent-${palette}-2)`,
    "--orb-3": `var(--agent-${palette}-3)`,
  } as CSSProperties;
  const label = status === "none" ? name : `${name}, ${status}`;
  return (
    <span
      role="img"
      aria-label={label}
      className={cx(styles.orb, styles[size])}
      style={colours}
    >
      <Icon name={icon} className={styles.glyph} />
      {status !== "none" && (
        <span className={cx(styles.status, styles[status])} />
      )}
    </span>
  );
}
