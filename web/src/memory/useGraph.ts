import { useEffect, useState } from "react";
import { getGraph, type GraphOut } from "../api/client";

export interface GraphState {
  /** Null until the first answer for this agent. */
  graph: GraphOut | null;
  /** Whether the daemon couldn't be reached (or refused) on the last try. */
  unreachable: boolean;
}

/** The graph of one agent's Store, or of every Store when `agent` is null. */
export function useGraph(agent: string | null): GraphState {
  const [state, setState] = useState<GraphState & { for: string | null }>({
    graph: null,
    unreachable: false,
    for: agent,
  });

  useEffect(() => {
    const controller = new AbortController();
    getGraph(agent, controller.signal).then(
      (graph) => {
        setState({ graph, unreachable: false, for: agent });
      },
      () => {
        if (!controller.signal.aborted)
          setState({ graph: null, unreachable: true, for: agent });
      },
    );
    return () => {
      controller.abort();
    };
  }, [agent]);

  return state.for === agent
    ? { graph: state.graph, unreachable: state.unreachable }
    : { graph: null, unreachable: false };
}
