import type { Agent } from "./agent";

// The prototype's team, for stories only.
export const pepper: Agent = {
  id: "pepper",
  name: "Pepper",
  area: "Assistant",
  icon: "spark",
  palette: "violet",
  status: "idle",
};
export const juno: Agent = {
  id: "juno",
  name: "Juno",
  area: "Daku Press shop",
  icon: "shop",
  palette: "coral",
  status: "busy",
};
export const wren: Agent = {
  id: "wren",
  name: "Wren",
  area: "Research",
  icon: "book",
  palette: "teal",
  status: "busy",
};
export const moss: Agent = {
  id: "moss",
  name: "Moss",
  area: "Home & family",
  icon: "home",
  palette: "lime",
  status: "idle",
};
export const penny: Agent = {
  id: "penny",
  name: "Penny",
  area: "Money",
  icon: "coin",
  palette: "gold",
  status: "idle",
};
export const team = [pepper, juno, wren, moss, penny];
