import type { Agent } from "../components/agent";

/** The one agent in v1: every thread is held by the Assistant. */
export const assistant: Agent = {
  id: "assistant",
  name: "Assistant",
  area: "Your assistant",
  icon: "spark",
  palette: "violet",
};

export const team: readonly Agent[] = [assistant];
