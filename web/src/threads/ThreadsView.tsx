import { useState } from "react";
import { createThread, stageAttachment } from "../api/client";
import { AgentAvatar } from "../components/AgentAvatar/AgentAvatar";
import { Composer } from "../components/Composer/Composer";
import { EmptyState } from "../components/EmptyState/EmptyState";
import { ListRow } from "../components/ListRow/ListRow";
import { SectionHeader } from "../components/SectionHeader/SectionHeader";
import { useAgent } from "../items/agents";
import { clockTime } from "../items/time";
import { onDesktop } from "../shell/screen";
import { ThreadPane } from "./ThreadPane";
import { useAttachments } from "./useAttachments";
import { useThreads } from "./useThreads";
import styles from "./ThreadsView.module.css";

export interface ThreadsViewProps {
  /** The open thread, from the route. */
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
  const [startFailed, setStartFailed] = useState(false);
  const files = useAttachments(stageAttachment);

  const start = (text: string) => {
    setStartFailed(false);
    createThread(text, files.ids()).then(
      (thread) => {
        files.clear();
        refresh();
        onOpen(thread.id);
      },
      () => {
        setStartFailed(true);
      },
    );
  };

  const open = threads?.find((t) => t.id === threadId);

  return (
    <div className={styles.view} data-thread-open={threadId !== null}>
      <div className={styles.list}>
        <Composer
          label="Start a new thread"
          placeholder="Start a new thread…"
          autoFocus={threadId === null && onDesktop()}
          onAttach={files.attach}
          attachments={files.attached}
          onDetach={files.detach}
          onSend={start}
        />
        {startFailed && (
          <p role="alert" className={styles.problem}>
            That thread didn’t start. Try again.
          </p>
        )}
        <SectionHeader title="Threads" variant="label" />
        {unreachable && (
          <p role="alert" className={styles.problem}>
            Can’t reach the daemon. Is it running? <code>ea status</code>
          </p>
        )}
        {threads?.length === 0 && (
          <EmptyState title="No threads yet">
            Start one above and the Assistant answers.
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
            Or start a new one from the box above.
          </EmptyState>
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
