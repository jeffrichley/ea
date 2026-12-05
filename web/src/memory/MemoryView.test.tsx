import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, expect, test } from "vitest";
import { App } from "../App";
import type { GraphOut } from "../api/client";
import { server } from "../test/server";

type Node = GraphOut["nodes"][number];

function node(overrides: Partial<Node> & Pick<Node, "ref" | "label">): Node {
  return {
    id: `assistant/${overrides.ref}`,
    agent: "assistant",
    type: overrides.ref.startsWith("r") ? "record" : "entity",
    kind: "person",
    current: true,
    card: {
      text: "",
      source: "chat",
      last_confirmed: "2026-01-01T00:00:00+00:00",
    },
    ...overrides,
  };
}

const graph: GraphOut = {
  agents: ["assistant", "scout"],
  nodes: [
    node({
      ref: "e1",
      label: "Dana",
      card: {
        text: "Dana runs the clinic",
        source: "chat",
        last_confirmed: "2026-01-01T00:00:00+00:00",
      },
    }),
    node({ ref: "e2", label: "Acme", kind: "organization" }),
    node({ ref: "r1", label: "Dana is a nurse", kind: "fact", current: false }),
    node({ ref: "r2", label: "Dana is a charge nurse", kind: "fact" }),
    node({
      ref: "r3",
      label: "Dana has a cat",
      kind: "fact",
      current: false,
      card: {
        text: "",
        source: "email",
        last_confirmed: "2026-01-01T00:00:00+00:00",
        valid_to: "2026-02-01T00:00:00+00:00",
      },
    }),
  ],
  edges: [
    { from: "assistant/e1", to: "assistant/e2", type: "works at" },
    { from: "assistant/r1", to: "assistant/e1", type: "about" },
    { from: "assistant/r2", to: "assistant/e1", type: "about" },
    { from: "assistant/r3", to: "assistant/e1", type: "about" },
    { from: "assistant/r2", to: "assistant/r1", type: "supersedes" },
  ],
};

function graphIs(body: GraphOut) {
  server.use(
    http.get("*/memory/graph", ({ request }) => {
      const agent = new URL(request.url).searchParams.get("agent");
      return HttpResponse.json(
        agent === null
          ? body
          : { ...body, nodes: body.nodes.filter((n) => n.agent === agent) },
      );
    }),
  );
}

beforeEach(() => {
  window.location.hash = "#/memory";
});

test("the Memory tab draws only current nodes", async () => {
  graphIs(graph);
  render(<App />);

  const picture = await screen.findByRole("group", {
    name: "Graph of what is known",
  });
  const nodes = within(picture).getAllByRole("button");
  expect(nodes).toHaveLength(3);
  expect(
    within(picture).queryByRole("button", { name: /^Dana is a nurse,/ }),
  ).toBeNull();
  expect(screen.getByText("2 earlier versions hidden")).toBeVisible();
});

test("Show history draws what is no longer current and drops the note", async () => {
  graphIs(graph);
  render(<App />);
  await screen.findByRole("group", { name: "Graph of what is known" });

  await userEvent.click(screen.getByRole("switch", { name: "Show history" }));

  const picture = screen.getByRole("group", { name: "Graph of what is known" });
  expect(within(picture).getAllByRole("button")).toHaveLength(5);
  expect(screen.queryByText(/earlier versions? hidden/)).toBeNull();
});

test("a record's card lists the earlier versions it replaces", async () => {
  graphIs(graph);
  render(<App />);
  await userEvent.click(
    await screen.findByRole("button", { name: /^Dana is a charge nurse,/ }),
  );

  const card = screen.getByRole("region", { name: "Selected node" });
  const toggle = within(card).getByRole("button", {
    name: "Replaces 1 earlier version",
  });
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  await userEvent.click(toggle);

  expect(toggle).toHaveAttribute("aria-expanded", "true");
  expect(within(card).getByText("Dana is a nurse")).toBeVisible();
  expect(within(card).getByText(/source chat/)).toBeVisible();
});

test("an entity's card lists its ended records", async () => {
  graphIs(graph);
  render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: /^Dana,/ }));

  const card = screen.getByRole("region", { name: "Selected node" });
  await userEvent.click(within(card).getByRole("button", { name: "1 ended" }));

  expect(within(card).getByText("Dana has a cat")).toBeVisible();
  expect(within(card).queryByText("Dana is a nurse")).toBeNull();
});

test("selecting a node shows its card with its links", async () => {
  graphIs(graph);
  render(<App />);
  expect(await screen.findByText(/Select a node/i)).toBeVisible();

  await userEvent.click(await screen.findByRole("button", { name: /^Dana,/ }));

  const card = screen.getByRole("region", { name: "Selected node" });
  expect(within(card).getByText("Dana runs the clinic")).toBeVisible();
  expect(within(card).getByText("works at")).toBeVisible();
  expect(within(card).getByRole("button", { name: "Acme" })).toBeVisible();
});

test("a link in a card moves the selection to the other end", async () => {
  graphIs(graph);
  render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: /^Dana,/ }));

  const card = screen.getByRole("region", { name: "Selected node" });
  await userEvent.click(within(card).getByRole("button", { name: "Acme" }));

  expect(
    within(screen.getByRole("region", { name: "Selected node" })).getByRole(
      "heading",
      { name: "Acme" },
    ),
  ).toBeVisible();
});

test("a node is picked with the keyboard", async () => {
  graphIs(graph);
  render(<App />);
  const dana = await screen.findByRole("button", { name: /^Dana,/ });

  dana.focus();
  await userEvent.keyboard("{Enter}");

  expect(dana).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("region", { name: "Selected node" })).toBeVisible();
});

test("a record that is no longer current says so", async () => {
  graphIs(graph);
  render(<App />);
  await userEvent.click(
    await screen.findByRole("switch", { name: "Show history" }),
  );

  await userEvent.click(
    await screen.findByRole("button", { name: /^Dana is a nurse,/ }),
  );

  expect(screen.getByText("not current")).toBeVisible();
});

test("one agent's Store is chosen from the control", async () => {
  graphIs({
    ...graph,
    nodes: [
      ...graph.nodes,
      node({ ref: "e1", label: "Pip", agent: "scout", id: "scout/e1" }),
    ],
  });
  render(<App />);
  await screen.findByRole("button", { name: /^Pip,/ });

  await userEvent.click(screen.getByRole("radio", { name: "assistant" }));

  await screen.findByRole("button", { name: /^Dana,/ });
  expect(screen.queryByRole("button", { name: /^Pip,/ })).toBeNull();
});

test("an empty Store says so", async () => {
  graphIs({ agents: [], nodes: [], edges: [] });
  render(<App />);

  expect(await screen.findByText("Nothing known yet")).toBeVisible();
});

test("a daemon that can't be reached is said so", async () => {
  server.use(http.get("*/memory/graph", () => HttpResponse.error()));
  render(<App />);

  expect(await screen.findByRole("alert")).toHaveTextContent(/daemon/);
});
