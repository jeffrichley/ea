import { createContext, useContext, type ReactNode } from "react";
import type { Agent } from "../components/agent";

const AgentsContext = createContext<readonly Agent[]>([]);

/** The team, so an item can draw the agent its ids name. */
export function AgentsProvider({
  agents,
  children,
}: {
  agents: readonly Agent[];
  children: ReactNode;
}) {
  return <AgentsContext value={agents}>{children}</AgentsContext>;
}

/** An agent's name, by its id. */
export function AgentName({ id }: { id: string }) {
  return <>{useAgent(id).name}</>;
}

/**
 * The agent with this id. One the PWA hasn't heard of (removed, or newer than its
 * team list) still draws, under its id, rather than breaking the thread.
 */
export function useAgent(id: string): Agent {
  const agents = useContext(AgentsContext);
  return (
    agents.find((agent) => agent.id === id) ?? {
      id,
      name: id,
      area: "Unknown agent",
      icon: "spark",
      palette: "violet",
    }
  );
}
