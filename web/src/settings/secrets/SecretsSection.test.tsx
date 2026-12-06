import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, expect, test } from "vitest";
import type { SecretOut, UseOut } from "../../api/client";
import { server } from "../../test/server";
import { SecretsSection } from "./SecretsSection";

const VALUE = "s3cr3t-token-VALUE-9f2c";

let secrets: SecretOut[];
let uses: UseOut[];
let stored: unknown[];
let queries: string[];

const use = (agent: string, secret: string, outcome = "ok"): UseOut => ({
  agent,
  secret,
  verb: "mail search",
  tag: "read",
  at: "2026-01-02T03:04:05+00:00",
  outcome,
});

beforeEach(() => {
  secrets = [
    {
      name: "mail-pepper",
      agents: ["assistant"],
      last_used: null,
      stale: false,
    },
  ];
  uses = [];
  stored = [];
  queries = [];
  server.use(
    http.get("*/secrets", () => HttpResponse.json(secrets)),
    http.get("*/secrets/agents", () =>
      HttpResponse.json(["assistant", "scout"]),
    ),
    http.get("*/secrets/uses", ({ request }) => {
      const url = new URL(request.url);
      queries.push(url.search);
      const agent = url.searchParams.get("agent");
      const secret = url.searchParams.get("secret");
      return HttpResponse.json(
        uses.filter(
          (u) =>
            (!agent || u.agent === agent) && (!secret || u.secret === secret),
        ),
      );
    }),
    http.post("*/secrets", async ({ request }) => {
      const body = (await request.json()) as {
        name: string;
        agents: string[];
      };
      stored.push(body);
      secrets.push({
        name: body.name,
        agents: body.agents,
        last_used: null,
        stale: false,
      });
      return new HttpResponse(null, { status: 204 });
    }),
    http.post("*/secrets/:name/grants", async ({ params, request }) => {
      const { agent } = (await request.json()) as { agent: string };
      secrets.find((s) => s.name === params.name)?.agents.push(agent);
      return new HttpResponse(null, { status: 204 });
    }),
    http.delete("*/secrets/:name/grants/:agent", ({ params }) => {
      const found = secrets.find((s) => s.name === params.name);
      if (found) found.agents = found.agents.filter((a) => a !== params.agent);
      return new HttpResponse(null, { status: 204 });
    }),
  );
});

test("the form stores a secret from a masked box for the agents ticked", async () => {
  render(<SecretsSection />);

  await userEvent.type(
    await screen.findByLabelText("Secret name"),
    "mail-work",
  );
  const value = screen.getByLabelText("Secret value");
  await userEvent.type(value, VALUE);
  await userEvent.click(screen.getByRole("checkbox", { name: "scout" }));
  await userEvent.click(screen.getByRole("button", { name: "Store secret" }));

  expect(value).toHaveAttribute("type", "password");
  await waitFor(() => {
    expect(stored).toEqual([
      { name: "mail-work", value: VALUE, agents: ["scout"] },
    ]);
  });
  expect(
    await screen.findByRole("group", { name: "Grants of mail-work" }),
  ).toBeVisible();
  expect(screen.getByLabelText("Secret value")).toHaveValue("");
  expect(screen.queryByText(VALUE)).toBeNull();
});

test("a recovery key the daemon returns for a stored secret is shown once", async () => {
  server.use(
    http.post("*/secrets", () =>
      HttpResponse.json({ recovery_key: "word-word-word-word" }),
    ),
  );
  render(<SecretsSection />);

  await userEvent.type(
    await screen.findByLabelText("Secret name"),
    "mail-work",
  );
  await userEvent.type(screen.getByLabelText("Secret value"), VALUE);
  await userEvent.click(screen.getByRole("button", { name: "Store secret" }));

  expect(await screen.findByText("word-word-word-word")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: /saved it/ }));

  expect(screen.queryByText("word-word-word-word")).toBeNull();
  expect(screen.getByLabelText("Secret name")).toHaveValue("");
});

test("a refused store says so and keeps what was typed", async () => {
  server.use(
    http.post("*/secrets", () => new HttpResponse(null, { status: 422 })),
  );
  render(<SecretsSection />);

  await userEvent.type(
    await screen.findByLabelText("Secret name"),
    "mail-work",
  );
  await userEvent.type(screen.getByLabelText("Secret value"), VALUE);
  await userEvent.click(screen.getByRole("button", { name: "Store secret" }));

  expect(await screen.findByRole("status")).toHaveTextContent(
    /couldn't store/i,
  );
  expect(screen.getByLabelText("Secret name")).toHaveValue("mail-work");
});

test("each secret lists its grants and offers the agents without one", async () => {
  render(<SecretsSection />);

  const grants = await screen.findByRole("group", {
    name: "Grants of mail-pepper",
  });

  expect(
    within(grants).getByRole("button", {
      name: "Remove assistant from mail-pepper",
    }),
  ).toBeVisible();
  expect(
    within(grants).getByRole("button", { name: "Grant mail-pepper to scout" }),
  ).toBeVisible();
});

test("the principal adds an agent to a secret's grants", async () => {
  render(<SecretsSection />);

  await userEvent.click(
    await screen.findByRole("button", { name: "Grant mail-pepper to scout" }),
  );

  expect(
    await screen.findByRole("button", {
      name: "Remove scout from mail-pepper",
    }),
  ).toBeVisible();
});

test("the principal removes an agent from a secret's grants", async () => {
  render(<SecretsSection />);

  await userEvent.click(
    await screen.findByRole("button", {
      name: "Remove assistant from mail-pepper",
    }),
  );

  expect(
    await screen.findByRole("button", {
      name: "Grant mail-pepper to assistant",
    }),
  ).toBeVisible();
  expect(secrets[0]?.agents).toEqual([]);
});

test("a failed grant change is reported", async () => {
  server.use(
    http.post(
      "*/secrets/:name/grants",
      () => new HttpResponse(null, { status: 503 }),
    ),
  );
  render(<SecretsSection />);

  await userEvent.click(
    await screen.findByRole("button", { name: "Grant mail-pepper to scout" }),
  );

  expect(await screen.findByRole("status")).toHaveTextContent(
    /couldn't grant/i,
  );
});

test("a secret the daemon flags unused for 90 days says so; a fresh one does not", async () => {
  secrets.push({
    name: "old-key",
    agents: [],
    last_used: null,
    stale: true,
  });
  render(<SecretsSection />);

  await screen.findByRole("group", { name: "Grants of old-key" });

  expect(screen.getAllByText(/unused for 90 days/i)).toHaveLength(1);
});

test("the usage log shows each use and never a value", async () => {
  uses = [
    use("assistant", "mail-pepper"),
    use("scout", "mail-pepper", "ungranted"),
  ];
  render(<SecretsSection />);

  const log = await screen.findByRole("list", { name: "Usage log" });

  await waitFor(() => {
    expect(within(log).getAllByRole("listitem")).toHaveLength(2);
  });
  expect(within(log).getByText("ungranted")).toBeVisible();
  expect(document.body).not.toHaveTextContent(VALUE);
});

test("the usage log filters by agent and by secret", async () => {
  secrets.push({
    name: "mail-work",
    agents: ["scout"],
    last_used: null,
    stale: false,
  });
  uses = [
    use("assistant", "mail-pepper"),
    use("scout", "mail-work"),
    use("scout", "mail-pepper", "ungranted"),
  ];
  render(<SecretsSection />);
  const log = await screen.findByRole("list", { name: "Usage log" });
  await waitFor(() => {
    expect(within(log).getAllByRole("listitem")).toHaveLength(3);
  });

  await userEvent.selectOptions(screen.getByLabelText("Agent"), "scout");
  await waitFor(() => {
    expect(within(log).getAllByRole("listitem")).toHaveLength(2);
  });
  await userEvent.selectOptions(screen.getByLabelText("Secret"), "mail-work");

  await waitFor(() => {
    expect(within(log).getAllByRole("listitem")).toHaveLength(1);
  });
  expect(queries.at(-1)).toBe("?agent=scout&secret=mail-work");
});
