import type { AgentPalette, AgentStatus } from "./AgentAvatar/AgentAvatar";
import type { IconName } from "./Icon/Icon";

/** What a component needs to show an agent: who it is, its area, how it looks. */
export interface Agent {
  id: string;
  name: string;
  /** The area it owns: "Research", "Daku Press shop". */
  area: string;
  icon: IconName;
  palette: AgentPalette;
  status?: AgentStatus;
}
