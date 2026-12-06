import type {
  ApprovalAnswer,
  ApprovalRequestItem,
  AskState,
  ChoiceAnswer,
  ChoiceItem,
  ChoiceOption,
  SecretRequestItem,
} from "../items/types";
import type { ApprovalDecision } from "../items/ApprovalRequest/ApprovalRequest";
import type { AskAnswer, ItemOut } from "./client";

type Body = Record<string, unknown>;

const states: readonly string[] = ["open", "answered", "withdrawn", "overdue"];

function isBody(value: unknown): value is Body {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function str(value: unknown): value is string {
  return typeof value === "string";
}

function askState(value: unknown): AskState | null {
  return str(value) && states.includes(value) ? (value as AskState) : null;
}

function neededBy(value: unknown): string | null {
  return str(value) ? value : null;
}

function approvalAnswer(value: unknown): ApprovalAnswer | null | undefined {
  if (value === null || value === undefined) return null;
  if (!isBody(value) || !str(value.at) || !str(value.via)) return undefined;
  const base = { at: value.at, via: value.via };
  if (value.decision === "declined") return { ...base, decision: "declined" };
  if (value.decision === "approved") {
    return {
      ...base,
      decision: "approved",
      edited_payload: str(value.edited_payload) ? value.edited_payload : null,
      standing_rule_scope: str(value.standing_rule_scope)
        ? value.standing_rule_scope
        : null,
    };
  }
  return undefined;
}

/** An approval request as the daemon saves it, or null if its body can't be read. */
export function toApproval(
  out: ItemOut,
  base: ApprovalRequestBase,
): ApprovalRequestItem | null {
  const { action, why, needed_by: due } = out.body;
  const state = askState(out.body.state);
  const answer = approvalAnswer(out.body.answer);
  if (
    !isBody(action) ||
    !str(action.kind) ||
    !str(action.summary) ||
    !str(action.target) ||
    (action.acts_as !== "you" && action.acts_as !== "agent") ||
    !str(why) ||
    state === null ||
    answer === undefined
  ) {
    return null;
  }
  return {
    ...base,
    type: "approval_request",
    agent_id: out.author,
    action: {
      kind: action.kind,
      summary: action.summary,
      target: action.target,
      acts_as: action.acts_as,
      payload: str(action.payload) ? action.payload : null,
      payload_editable: action.payload_editable === true,
    },
    why,
    // Standing rules are a later ticket (#41): the daemon gates nothing yet.
    waited_because: { kind: "no_rule" },
    proposed_rule_scope: null,
    needed_by: neededBy(due),
    state,
    answer,
  };
}

type ApprovalRequestBase = Pick<
  ApprovalRequestItem,
  "id" | "schema_version" | "gist" | "posted_at"
>;

function options(value: unknown): ChoiceOption[] | null {
  if (!Array.isArray(value)) return null;
  const listed: ChoiceOption[] = [];
  for (const entry of value as unknown[]) {
    if (!isBody(entry) || !str(entry.id) || !str(entry.label)) return null;
    listed.push({
      id: entry.id,
      label: entry.label,
      detail: str(entry.detail) ? entry.detail : null,
    });
  }
  return listed;
}

function choiceAnswer(value: unknown): ChoiceAnswer | null | undefined {
  if (value === null || value === undefined) return null;
  if (!isBody(value) || !str(value.at) || !str(value.via)) return undefined;
  const base = { at: value.at, via: value.via };
  if (str(value.option_id)) return { ...base, option_id: value.option_id };
  if (str(value.something_else)) {
    return { ...base, something_else: value.something_else };
  }
  return undefined;
}

/** A choice as the daemon saves it, or null if its body can't be read. */
export function toChoice(
  out: ItemOut,
  base: ApprovalRequestBase,
): ChoiceItem | null {
  const { question, recommended_option_id: recommended } = out.body;
  const listed = options(out.body.options);
  const state = askState(out.body.state);
  const answer = choiceAnswer(out.body.answer);
  if (
    !str(question) ||
    listed === null ||
    !str(recommended) ||
    state === null ||
    answer === undefined
  ) {
    return null;
  }
  return {
    ...base,
    type: "choice",
    agent_id: out.author,
    question,
    options: listed,
    recommended_option_id: recommended,
    allow_something_else: out.body.allow_something_else === true,
    state,
    answer,
  };
}

/** What the daemon is sent for an approval decision made on a card. */
export function toApprovalAnswer(decision: ApprovalDecision): AskAnswer {
  return decision.decision === "approved"
    ? { decision: "approved", edited_payload: decision.edited_payload }
    : { decision: "declined" };
}

function secretState(
  state: AskState,
  how: string | null,
): SecretRequestItem["state"] {
  if (state === "withdrawn") return "withdrawn";
  if (state !== "answered") return "open";
  return how === "declined" ? "declined" : "supplied";
}

const hows = ["supplied", "linked", "connected", "declined"] as const;

function secretAnswer(value: unknown): SecretRequestItem["answer"] | undefined {
  if (value === null || value === undefined) return null;
  if (!isBody(value) || !str(value.at) || !str(value.via)) return undefined;
  const how = hows.find((h) => h === value.how);
  return how === undefined ? undefined : { at: value.at, via: value.via, how };
}

/** Only an http(s) link is offered: the agent that asked chose it. */
function helpLink(value: unknown): string | null {
  return str(value) && /^https?:\/\//.test(value) ? value : null;
}

/** A secret request as the daemon saves it, or null if its body can't be read. */
export function toSecret(
  out: ItemOut,
  base: ApprovalRequestBase,
): SecretRequestItem | null {
  const { name, why, unlocks, method } = out.body;
  const state = askState(out.body.state);
  const answer = secretAnswer(out.body.answer);
  if (
    !str(name) ||
    !str(why) ||
    !str(unlocks) ||
    state === null ||
    answer === undefined ||
    !isBody(method) ||
    (method.kind !== "paste" &&
      !(
        method.kind === "connect" &&
        str(method.provider) &&
        str(method.account) &&
        (method.access === "read" || method.access === "act")
      ))
  ) {
    return null;
  }
  return {
    ...base,
    type: "secret_request",
    agent_id: out.author,
    name,
    why,
    unlocks,
    help_url: helpLink(out.body.help_url),
    act: out.body.act === true,
    method:
      method.kind === "paste"
        ? { kind: "paste" }
        : {
            kind: "connect",
            provider: String(method.provider),
            account: String(method.account),
            access: method.access === "act" ? "act" : "read",
          },
    state: secretState(state, answer?.how ?? null),
    answer,
  };
}
