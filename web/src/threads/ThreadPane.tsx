import { useEffect, useRef, useState } from "react";
import {
  answerAsk,
  postMessage,
  stopThread,
  uploadAttachment,
  type AskAnswer,
  type ThreadOut,
} from "../api/client";
import { toItem } from "../api/toItem";
import { Button } from "../components/Button/Button";
import {
  Composer,
  type PendingAttachment,
} from "../components/Composer/Composer";
import { Message } from "../components/Message/Message";
import { Toast } from "../components/Toast/Toast";
import a11y from "../components/visuallyHidden.module.css";
import { useAgent } from "../items/agents";
import { Markdown } from "../items/Markdown/Markdown";
import { ThreadItem } from "../items/ThreadItem/ThreadItem";
import { useThread } from "./useThread";
import styles from "./ThreadPane.module.css";

export interface ThreadPaneProps {
  threadId: string;
  /** Known once the thread list has it; a thread just opened may not be there yet. */
  thread: ThreadOut | undefined;
  /** Leave the thread, back to the list (the phone's way out). */
  onBack: () => void;
  /** Tell the list something happened here, so it asks again. */
  onActivity: () => void;
}

type Attached = PendingAttachment & { id?: string };

let nextKey = 0;

/** One thread: its items as they arrive, the reply being written, and a composer. */
export function ThreadPane({
  threadId,
  thread,
  onBack,
  onActivity,
}: ThreadPaneProps) {
  const holderId = thread?.holder ?? "assistant";
  const holder = useAgent(holderId);
  const { items, writing, apply } = useThread(threadId);
  const [failed, setFailed] = useState(false);
  const [refused, setRefused] = useState(false);
  const [attached, setAttached] = useState<Attached[]>([]);
  const end = useRef<HTMLDivElement>(null);

  const last = items.at(-1);
  const waiting = writing === "" && last?.author === "principal";

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [items.length, writing, waiting]);

  const attach = (files: File[]) => {
    for (const file of files) {
      const key = `${String(Date.now())}-${String(nextKey++)}`;
      const change = (patch: Partial<Attached>) => {
        setAttached((all) =>
          all.map((a) => (a.key === key ? { ...a, ...patch } : a)),
        );
      };
      setAttached((all) => [
        ...all,
        { key, name: file.name, state: "uploading" },
      ]);
      uploadAttachment(threadId, file).then(
        (saved) => {
          change({ state: "ready", id: saved.id });
        },
        () => {
          change({ state: "failed" });
        },
      );
    }
  };

  const send = (text: string) => {
    setFailed(false);
    const ids = attached.flatMap((a) => (a.id === undefined ? [] : [a.id]));
    postMessage(threadId, text, ids).then(
      () => {
        setAttached([]);
        onActivity();
      },
      () => {
        setFailed(true);
      },
    );
  };

  const answer = (itemId: string, answer: AskAnswer) => {
    setRefused(false);
    answerAsk(threadId, itemId, answer).then(
      (saved) => {
        apply(saved);
        onActivity();
      },
      () => {
        setRefused(true);
      },
    );
  };

  const running = writing !== "" || waiting;
  const stop = () => {
    void stopThread(threadId).then(onActivity, () => {
      setFailed(true);
    });
  };

  return (
    <section className={styles.pane} aria-label="Thread">
      <header className={styles.head}>
        <Button
          variant="ghost"
          size="sm"
          className={styles.back}
          onClick={onBack}
        >
          ‹ Threads
        </Button>
        <h2 className={styles.title}>{thread?.title ?? "Thread"}</h2>
        <p className={styles.holder}>Held by {holder.name}</p>
      </header>
      <div className={styles.items} role="log" aria-label="Messages">
        {items.map((item) => (
          <ThreadItem
            key={item.id}
            item={toItem(item, holderId)}
            onApprovalAnswer={(itemId, decision) => {
              answer(
                itemId,
                decision.decision === "approved"
                  ? {
                      decision: "approved",
                      edited_payload: decision.edited_payload,
                    }
                  : { decision: "declined" },
              );
            }}
            onChoiceAnswer={answer}
          />
        ))}
        {writing !== "" && (
          <Message kind="agent" from={holder}>
            <Markdown>{writing}</Markdown>
          </Message>
        )}
        {waiting && <Message kind="typing" from={holder} />}
        <div ref={end} />
      </div>
      <p className={a11y.hidden} role="status">
        {running ? `${holder.name} is writing` : ""}
      </p>
      {running && (
        <div className={styles.stop}>
          <Button variant="ghost" size="sm" onClick={stop}>
            Stop
          </Button>
        </div>
      )}
      {refused && <Toast>That answer didn’t go through. Try again.</Toast>}
      {failed && <Toast>Your message didn’t send. Try again.</Toast>}
      <div className={styles.composer}>
        <Composer
          label="Message"
          placeholder={`Message the ${holder.name}…`}
          onSend={send}
          onAttach={attach}
          attachments={attached}
          onDetach={(key) => {
            setAttached((all) => all.filter((a) => a.key !== key));
          }}
        />
      </div>
    </section>
  );
}
