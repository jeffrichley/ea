import type { Decorator } from "@storybook/react-vite";
import { team } from "../components/sampleAgents";
import { AgentsProvider } from "./agents";

/** Stories only: items draw the prototype's team. */
export const withTeam: Decorator = (Story) => (
  <AgentsProvider agents={team}>
    <Story />
  </AgentsProvider>
);
