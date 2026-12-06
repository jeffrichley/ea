import { useState, type ReactNode } from "react";
import {
  answerAsk,
  answerHeldAsk,
  markFailureSeen,
  markNoticeSeen,
  type BriefNotice,
  type FailureOut,
  type TaskOut,
} from "../api/client";
import { toApprovalAnswer } from "../api/toAsk";
import { toItem } from "../api/toItem";
import { AgentAvatar } from "../components/AgentAvatar/AgentAvatar";
import { Badge } from "../components/Badge/Badge";
import { Button } from "../components/Button/Button";
import { Card } from "../components/Card/Card";
import { EmptyState } from "../components/EmptyState/EmptyState";
import { ListRow } from "../components/ListRow/ListRow";
import { SectionHeader } from "../components/SectionHeader/SectionHeader";
import { Toast } from "../components/Toast/Toast";
import { requestFor, useGoogleConnect } from "../connect/ConnectSheet";
import { useAgent } from "../items/agents";
import { CardActions, CardNote, ItemCard } from "../items/ItemCard/ItemCard";
import { DoneControl } from "../ledger/DoneControl";
import { clockTime, dayTime } from "../items/time";
import { ThreadItem } from "../items/ThreadItem/ThreadItem";
import type { Route } from "../shell/route";
import { useSecretChoices } from "../items/SecretRequest/useSecretChoices";
import { useBrief } from "./useBrief";
import styles from "./HomeView.module.css";

const words = [
  "No",
  "One",
  "Two",
  "Three",
  "Four",
  "Five",
  "Six",
  "Seven",
  "Eight",
  "Nine",
  "Ten",
];

function count(n: number): string {
  return words[n] ?? String(n);
}

function Headline({ needs, handled }: { needs: number; handled: number }) {
  const team =
    handled === 0
      ? "Nothing finished yet."
      : `The team handled ${String(handled)}.`;
  return (
    <h1 className={styles.headline}>
      {needs === 0 ? (
        <span className={styles.hi}>All clear.</span>
      ) : (
        <span className={styles.hi}>
          {count(needs)} {needs === 1 ? "thing needs" : "things need"} you.
        </span>
      )}{" "}
      {team}
    </h1>
  );
}

function AgentName({ id }: { id: string }) {
  return <>{useAgent(id).name}</>;
}

function Who({ id }: { id: string }) {
  const agent = useAgent(id);
  return <AgentAvatar {...agent} size="sm" />;
}

const capped = ["cap_turns", "cap_time"];

function Failure({
  failure,
  go,
  onSeen,
}: {
  failure: FailureOut;
  go: (route: Route) => void;
  onSeen: () => void;
}) {
  const { task } = failure;
  const cap = capped.includes(failure.outcome);
  return (
    <ItemCard
      agentId={task.assignee}
      postedAt={failure.at}
      badges={
        <Badge tone="danger" shape="pill">
          {cap ? "Hit its cap" : "Failed"}
        </Badge>
      }
      title={
        <>
          <AgentName id={task.assignee} /> could not finish {task.name}
        </>
      }
    >
      <CardNote>{failure.what}</CardNote>
      <CardActions>
        {task.thread_id !== null && (
          <Button
            size="sm"
            onClick={() => {
              go({ tab: "threads", threadId: task.thread_id });
            }}
          >
            Open thread
          </Button>
        )}
        <Button
          variant="ghost"
          size="sm"
          onClick={() => {
            go({ tab: "ledger", threadId: null });
          }}
        >
          Open Ledger
        </Button>
        <Button variant="ghost" size="sm" onClick={onSeen}>
          Got it
        </Button>
      </CardActions>
    </ItemCard>
  );
}

function Held({
  task,
  go,
  onClosed,
}: {
  task: TaskOut;
  go: (route: Route) => void;
  onClosed: () => void;
}) {
  return (
    <ItemCard
      agentId={task.requester}
      postedAt={task.created_at}
      badges={
        <Badge tone="warning" shape="pill">
          Needs you
        </Badge>
      }
      title={task.name}
    >
      {task.brief !== "" && <CardNote>{task.brief}</CardNote>}
      {task.due !== null && <CardNote>Due {dayTime(task.due)}</CardNote>}
      <CardActions>
        <DoneControl task={task} onClosed={onClosed} />
        <Button
          variant="ghost"
          size="sm"
          onClick={() => {
            go({ tab: "ledger", threadId: null });
          }}
        >
          Open Ledger
        </Button>
      </CardActions>
    </ItemCard>
  );
}

function Notice({
  notice,
  onSeen,
}: {
  notice: BriefNotice;
  onSeen: () => void;
}) {
  return (
    <ItemCard
      agentId="assistant"
      postedAt={notice.created_at}
      badges={
        <Badge tone={notice.urgent ? "danger" : "neutral"} shape="pill">
          {notice.urgent ? "Urgent notice" : "Notice"}
        </Badge>
      }
      title={notice.gist}
    >
      <CardActions>
        <Button variant="ghost" size="sm" onClick={onSeen}>
          Got it
        </Button>
      </CardActions>
    </ItemCard>
  );
}

function statusLine(task: TaskOut): ReactNode {
  if (task.status === "running") return "Working on it";
  if (task.blocked_by.length > 0) return "Waits for another task";
  return "Starting";
}

function Moving({ task }: { task: TaskOut }) {
  return (
    <li>
      <Card className={styles.moving}>
        <div className={styles.movingHead}>
          <Who id={task.assignee} />
          <b>
            <AgentName id={task.assignee} />
          </b>
          {task.requester !== task.assignee && (
            <span className={styles.from}>
              from <AgentName id={task.requester} />
            </span>
          )}
        </div>
        <p className={styles.movingText}>{task.name}</p>
        <p className={styles.movingMeta}>
          <Badge
            tone={task.status === "running" ? "accent" : "neutral"}
            shape="pill"
          >
            {statusLine(task)}
          </Badge>
          {task.due !== null && <span>Due {dayTime(task.due)}</span>}
        </p>
      </Card>
    </li>
  );
}

/**
 * Home: what needs the principal (asks they can answer here, failed or capped runs,
 * tasks held for them, notices from no thread), what the team is moving, and what got
 * done. It asks the daemon again whenever the daemon says something changed.
 */
export function HomeView({ go }: { go: (route: Route) => void }) {
  const { brief, unreachable, refresh } = useBrief();
  const [refused, setRefused] = useState(false);
  const choices = useSecretChoices(
    brief?.asks.some(
      (ask) => ask.type === "secret_request" && ask.body.state === "open",
    ) ?? false,
  );
  const { connect, sheet } = useGoogleConnect();

  const answer = (
    threadId: string,
    itemId: string,
    body: Parameters<typeof answerAsk>[2],
  ) => {
    setRefused(false);
    // An ask filed with no thread has an empty thread id; its id is its task's.
    const sent =
      threadId === ""
        ? answerHeldAsk(itemId, body)
        : answerAsk(threadId, itemId, body);
    sent.then(refresh, () => {
      setRefused(true);
      refresh();
    });
  };
  const seen = (id: string) => {
    void markNoticeSeen(id).then(refresh, refresh);
  };

  const needs =
    brief === null
      ? 0
      : brief.asks.length +
        brief.held.length +
        brief.failures.length +
        brief.notices.length;

  return (
    <div className={styles.view}>
      <p className={styles.date}>
        {new Intl.DateTimeFormat(undefined, {
          weekday: "long",
          month: "long",
          day: "numeric",
        }).format(new Date())}
      </p>
      {unreachable && (
        <p role="alert" className={styles.problem}>
          Can’t reach the daemon. Is it running? <code>ea status</code>
        </p>
      )}
      {brief !== null && (
        <>
          <Headline needs={needs} handled={brief.handled} />

          <section aria-label="Needs you" className={styles.section}>
            <SectionHeader title="Needs you" count={needs} />
            {needs === 0 && (
              <EmptyState title="Nothing waiting on you">
                Hand the Assistant something, or enjoy the quiet.
              </EmptyState>
            )}
            <div className={styles.cards}>
              {brief.asks.map((ask) => (
                <ThreadItem
                  key={ask.id}
                  item={toItem(ask, "assistant")}
                  onApprovalAnswer={(itemId, decision) => {
                    answer(ask.thread_id, itemId, toApprovalAnswer(decision));
                  }}
                  onChoiceAnswer={(itemId, decision) => {
                    answer(ask.thread_id, itemId, decision);
                  }}
                  secretChoices={choices}
                  onSecretSupply={(itemId, value, alsoGrant) => {
                    answer(ask.thread_id, itemId, {
                      value,
                      also_grant: alsoGrant,
                    });
                  }}
                  onSecretLink={(itemId, secret, alsoGrant) => {
                    answer(ask.thread_id, itemId, {
                      link: secret,
                      also_grant: alsoGrant,
                    });
                  }}
                  onSecretConnect={(secret) => {
                    const request = requestFor(secret, {
                      thread_id: ask.thread_id,
                      item_id: secret.id,
                    });
                    if (request !== null) connect(request);
                  }}
                  onSecretDecline={(itemId) => {
                    answer(ask.thread_id, itemId, { decision: "declined" });
                  }}
                />
              ))}
              {brief.failures.map((failure) => (
                <Failure
                  key={failure.task.id}
                  failure={failure}
                  go={go}
                  onSeen={() => {
                    void markFailureSeen(failure.task.id).then(
                      refresh,
                      refresh,
                    );
                  }}
                />
              ))}
              {brief.held.map((task) => (
                <Held key={task.id} task={task} go={go} onClosed={refresh} />
              ))}
              {brief.notices.map((notice) => (
                <Notice
                  key={notice.id}
                  notice={notice}
                  onSeen={() => {
                    seen(notice.id);
                  }}
                />
              ))}
            </div>
          </section>

          <section
            aria-label="What the team is moving"
            className={styles.section}
          >
            <SectionHeader
              title="What the team is moving"
              count={brief.moving.length}
              action={
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    go({ tab: "ledger", threadId: null });
                  }}
                >
                  Open Ledger
                </Button>
              }
            />
            {brief.moving.length === 0 ? (
              <p className={styles.quiet}>Nothing moving right now.</p>
            ) : (
              <ul className={styles.movingGrid}>
                {brief.moving.map((task) => (
                  <Moving key={task.id} task={task} />
                ))}
              </ul>
            )}
          </section>

          <section aria-label="Done for you" className={styles.section}>
            <SectionHeader title="Done for you" count={brief.done.length} />
            {brief.wakes.length > 0 && (
              <Card>
                <ul className={styles.done} aria-label="Wake summaries">
                  {brief.wakes.map((wake) => (
                    <li key={wake.at}>
                      <ListRow
                        title={wake.gist}
                        trailing={
                          <time dateTime={wake.at}>{clockTime(wake.at)}</time>
                        }
                      />
                    </li>
                  ))}
                </ul>
              </Card>
            )}
            {brief.done.length === 0 ? (
              <p className={styles.quiet}>Nothing finished yet.</p>
            ) : (
              <Card>
                <ul className={styles.done}>
                  {brief.done.map((task) => (
                    <li key={task.id}>
                      <ListRow
                        title={task.name}
                        subtitle={
                          task.result_gist ?? <AgentName id={task.assignee} />
                        }
                        leading={<Who id={task.assignee} />}
                        trailing={
                          <span className={styles.doneEnd}>
                            <time dateTime={task.updated_at}>
                              {clockTime(task.updated_at)}
                            </time>
                            <Badge tone="success" shape="pill">
                              Done
                            </Badge>
                          </span>
                        }
                      />
                    </li>
                  ))}
                </ul>
              </Card>
            )}
          </section>
        </>
      )}
      {sheet}
      {refused && <Toast>That answer didn’t go through. Try again.</Toast>}
    </div>
  );
}
