import type { CSSProperties } from "react";
import { Icon, type IconName } from "../Icon/Icon";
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

const statusWords: Record<AgentStatus, string> = {
  idle: "idle",
  busy: "busy",
  none: "",
};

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
  const label = status === "none" ? name : `${name}, ${statusWords[status]}`;
  return (
    <span
      role="img"
      aria-label={label}
      className={[styles.orb, styles[size]].join(" ")}
      style={colours}
    >
      <Icon name={icon} className={styles.glyph} />
      {status !== "none" && (
        <span className={[styles.status, styles[status]].join(" ")} />
      )}
    </span>
  );
}
