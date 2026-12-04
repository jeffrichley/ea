import { AgentAvatar } from "../components/AgentAvatar/AgentAvatar";
import { Button } from "../components/Button/Button";
import { EmptyState } from "../components/EmptyState/EmptyState";
import { ListRow } from "../components/ListRow/ListRow";
import { SectionHeader } from "../components/SectionHeader/SectionHeader";
import { useAgent } from "../items/agents";
import { clockTime } from "../items/time";
import { NewThreadPane } from "./NewThreadPane";
import { ThreadPane } from "./ThreadPane";
import { useThreads } from "./useThreads";
import styles from "./ThreadsView.module.css";

/** The route's thread id for a thread not started yet. */
export const NEW_THREAD = "new";

export interface ThreadsViewProps {
  /** The open thread, from the route; `NEW_THREAD` for one not started yet. */
  threadId: string | null;
  onOpen: (threadId: string | null) => void;
}

function HolderAvatar({ id }: { id: string }) {
  return <AgentAvatar {...useAgent(id)} size="sm" />;
}

/**
 * The Threads tab: every thread with its latest gist, a way to start one, and the open
 * thread beside the list on a desktop, or in place of it on a phone.
 */
export function ThreadsView({ threadId, onOpen }: ThreadsViewProps) {
  const { threads, unreachable, refresh } = useThreads();
  const open = threads?.find((t) => t.id === threadId);

  return (
    <div className={styles.view} data-thread-open={threadId !== null}>
      <div className={styles.list}>
        <Button
          onClick={() => {
            onOpen(NEW_THREAD);
          }}
        >
          + New thread
        </Button>
        <SectionHeader title="Threads" variant="label" />
        {unreachable && (
          <p role="alert" className={styles.problem}>
            Can’t reach the daemon. Is it running? <code>ea status</code>
          </p>
        )}
        {threads?.length === 0 && (
          <EmptyState title="No threads yet">
            Start one with New thread, and the Assistant answers.
          </EmptyState>
        )}
        <ul className={styles.rows}>
          {threads?.map((thread) => (
            <li key={thread.id}>
              <ListRow
                title={thread.title}
                subtitle={thread.latest_gist ?? undefined}
                leading={<HolderAvatar id={thread.holder} />}
                trailing={clockTime(thread.updated_at)}
                selected={thread.id === threadId}
                onClick={() => {
                  onOpen(thread.id);
                }}
              />
            </li>
          ))}
        </ul>
      </div>
      <div className={styles.thread}>
        {threadId === null ? (
          <EmptyState title="Pick a thread">
            Or start a new one with New thread.
          </EmptyState>
        ) : threadId === NEW_THREAD ? (
          <NewThreadPane
            onStarted={(thread) => {
              refresh();
              onOpen(thread.id);
            }}
            onBack={() => {
              onOpen(null);
            }}
          />
        ) : (
          <ThreadPane
            key={threadId}
            threadId={threadId}
            thread={open}
            onBack={() => {
              onOpen(null);
            }}
            onActivity={refresh}
          />
        )}
      </div>
    </div>
  );
}
