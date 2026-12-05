import { AgentAvatar } from "../components/AgentAvatar/AgentAvatar";
import { Badge, type BadgeTone } from "../components/Badge/Badge";
import { Card } from "../components/Card/Card";
import { EmptyState } from "../components/EmptyState/EmptyState";
import { ListRow } from "../components/ListRow/ListRow";
import { SectionHeader } from "../components/SectionHeader/SectionHeader";
import { DoneControl } from "./DoneControl";
import { useAgent } from "../items/agents";
import { clockTime, dayTime } from "../items/time";
import { dayKey, PRINCIPAL, type Day, type Entry, type Lane } from "./model";
import { useLedger } from "./useLedger";
import styles from "./LedgerView.module.css";

const statusTone: Record<string, BadgeTone> = {
  running: "accent",
  done: "success",
  blocked: "danger",
};

function dayTitle(day: Day, now: Date): string {
  if (day.key === dayKey(now.toISOString())) return "Today";
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  if (day.key === dayKey(yesterday.toISOString())) return "Yesterday";
  return new Intl.DateTimeFormat(undefined, {
    weekday: "long",
    month: "short",
    day: "numeric",
  }).format(new Date(`${day.key}T12:00:00`));
}

const you = { name: "You", icon: "chat", palette: "gold" } as const;

function Who({ id }: { id: string }) {
  const agent = useAgent(id);
  return <AgentAvatar {...(id === PRINCIPAL ? you : agent)} size="sm" />;
}

function laneName(id: string, agentName: string): string {
  return id === PRINCIPAL ? "You" : agentName;
}

function TaskTime({ entry }: { entry: Entry }) {
  const end = entry.end === null ? "" : clockTime(entry.end);
  return (
    <time dateTime={entry.start} className={styles.time}>
      {clockTime(entry.start)}–{end}
    </time>
  );
}

function Details({ entry }: { entry: Entry }) {
  const { task, waitsFor } = entry;
  return (
    <span className={styles.details}>
      {task.block_reason !== null && <span>Blocked: {task.block_reason}</span>}
      {waitsFor.length > 0 && <span>Waits for {waitsFor.join(", ")}</span>}
      {task.result_gist !== null && <span>{task.result_gist}</span>}
      {task.due !== null && <span>Due {dayTime(task.due)}</span>}
      <code className={styles.id}>{task.id}</code>
    </span>
  );
}

function TaskRow({
  entry,
  waiting,
  onClosed,
}: {
  entry: Entry;
  waiting?: boolean;
  onClosed?: () => void;
}) {
  const { task } = entry;
  return (
    <li>
      <ListRow
        title={task.name}
        subtitle={<Details entry={entry} />}
        leading={<Who id={task.assignee} />}
        trailing={
          <span className={styles.trailing}>
            <Badge
              tone={
                waiting ? "warning" : (statusTone[task.status] ?? "neutral")
              }
              shape="pill"
            >
              {waiting ? "Waiting on you" : task.status}
            </Badge>
            <TaskTime entry={entry} />
          </span>
        }
      />
      {waiting === true && onClosed !== undefined && (
        <div className={styles.close}>
          <DoneControl task={task} onClosed={onClosed} />
        </div>
      )}
    </li>
  );
}

function AgentLane({ lane }: { lane: Lane }) {
  const agent = useAgent(lane.who);
  const name = laneName(lane.who, agent.name);
  return (
    <section aria-label={name} className={styles.lane}>
      <SectionHeader title={name} count={lane.entries.length} variant="label" />
      <ul className={styles.rows}>
        {lane.entries.map((entry) => (
          <TaskRow key={entry.task.id} entry={entry} />
        ))}
      </ul>
    </section>
  );
}

/**
 * The Ledger tab: what is waiting on the principal in amber, then each day with a lane
 * per agent of the tasks it worked.
 */
export function LedgerView() {
  const { model, unreachable, refresh } = useLedger();
  const now = new Date();
  const empty =
    model !== null && model.waiting.length === 0 && model.days.length === 0;

  return (
    <div className={styles.view}>
      <h1 className={styles.heading}>Ledger</h1>
      {unreachable && (
        <p role="alert" className={styles.problem}>
          Can’t reach the daemon. Is it running? <code>ea status</code>
        </p>
      )}
      {empty && (
        <EmptyState title="Nothing on the ledger yet">
          Tasks the team takes on show up here, by day.
        </EmptyState>
      )}
      {model !== null && model.waiting.length > 0 && (
        <Card
          as="section"
          aria-label="Waiting on you"
          data-tone="waiting"
          className={styles.waiting}
        >
          <SectionHeader
            title="Waiting on you"
            count={model.waiting.length}
            variant="label"
          />
          <ul className={styles.rows}>
            {model.waiting.map((entry) => (
              <TaskRow
                key={entry.task.id}
                entry={entry}
                waiting
                onClosed={refresh}
              />
            ))}
          </ul>
        </Card>
      )}
      {model?.days.map((day) => (
        <section
          key={day.key}
          aria-label={dayTitle(day, now)}
          className={styles.day}
        >
          <SectionHeader title={dayTitle(day, now)} />
          {day.lanes.map((lane) => (
            <AgentLane key={lane.who} lane={lane} />
          ))}
        </section>
      ))}
    </div>
  );
}
