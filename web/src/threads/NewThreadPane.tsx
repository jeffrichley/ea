import { useState } from "react";
import { createThread, stageAttachment, type ThreadOut } from "../api/client";
import { Button } from "../components/Button/Button";
import { Composer } from "../components/Composer/Composer";
import { EmptyState } from "../components/EmptyState/EmptyState";
import { Toast } from "../components/Toast/Toast";
import { useAttachments } from "./useAttachments";
import styles from "./ThreadPane.module.css";

export interface NewThreadPaneProps {
  /** The thread the first message started. */
  onStarted: (thread: ThreadOut) => void;
  /** Leave without starting one, back to the list (the phone's way out). */
  onBack: () => void;
}

/**
 * A thread not started yet: empty, with the message box ready. The first message,
 * with any files attached to it, starts the thread.
 */
export function NewThreadPane({ onStarted, onBack }: NewThreadPaneProps) {
  const files = useAttachments(stageAttachment);
  const [failed, setFailed] = useState(false);

  const start = (text: string) => {
    setFailed(false);
    createThread(text, files.ids()).then(
      (thread) => {
        files.clear();
        onStarted(thread);
      },
      () => {
        setFailed(true);
      },
    );
  };

  return (
    <section className={styles.pane} aria-label="New thread">
      <header className={styles.head}>
        <Button
          variant="ghost"
          size="sm"
          className={styles.back}
          onClick={onBack}
        >
          ‹ Threads
        </Button>
        <h2 className={styles.title}>New thread</h2>
        <p className={styles.holder}>The Assistant answers here</p>
      </header>
      <div className={styles.items}>
        <EmptyState title="What do you need?">
          Write it below, and attach anything that helps.
        </EmptyState>
      </div>
      {failed && <Toast>That thread didn’t start. Try again.</Toast>}
      <div className={styles.composer}>
        <Composer
          label="Message"
          placeholder="Message the Assistant…"
          autoFocus
          onSend={start}
          onAttach={files.attach}
          attachments={files.attached}
          onDetach={files.detach}
        />
      </div>
    </section>
  );
}
