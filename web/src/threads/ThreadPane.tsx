import { useEffect, useRef, useState } from "react";
import {
  answerAsk,
  postMessage,
  stopThread,
  uploadAttachment,
  type AskAnswer,
  type ThreadOut,
} from "../api/client";
import { toApprovalAnswer } from "../api/toAsk";
import { toItem } from "../api/toItem";
import { Button } from "../components/Button/Button";
import { Composer } from "../components/Composer/Composer";
import { Message } from "../components/Message/Message";
import { Toast } from "../components/Toast/Toast";
import a11y from "../components/visuallyHidden.module.css";
import { useAgent } from "../items/agents";
import { Markdown } from "../items/Markdown/Markdown";
import { ThreadItem } from "../items/ThreadItem/ThreadItem";
import { onDesktop } from "../shell/screen";
import { useSecretChoices } from "../items/SecretRequest/useSecretChoices";
import { useAttachments } from "./useAttachments";
import { requestFor, useGoogleConnect } from "../connect/ConnectSheet";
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

/** One thread: its items as they arrive, the reply being written, and a composer. */
export function ThreadPane({
  threadId,
  thread,
  onBack,
  onActivity,
}: ThreadPaneProps) {
  const holderId = thread?.holder ?? "assistant";
  const holder = useAgent(holderId);
  const { items, writing, running, apply } = useThread(threadId);
  const [failed, setFailed] = useState(false);
  const [refused, setRefused] = useState(false);
  const files = useAttachments((file) => uploadAttachment(threadId, file));
  const end = useRef<HTMLDivElement>(null);

  const waiting = running && writing === "";
  const choices = useSecretChoices(
    items.some((i) => i.type === "secret_request" && i.body.state === "open"),
  );

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [items.length, writing, waiting]);

  const send = (text: string) => {
    setFailed(false);
    postMessage(threadId, text, files.ids()).then(
      () => {
        files.clear();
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

  const { connect, sheet } = useGoogleConnect();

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
              answer(itemId, toApprovalAnswer(decision));
            }}
            onChoiceAnswer={answer}
            secretChoices={choices}
            onSecretSupply={(itemId, value, alsoGrant) => {
              answer(itemId, { value, also_grant: alsoGrant });
            }}
            onSecretLink={(itemId, secret, alsoGrant) => {
              answer(itemId, { link: secret, also_grant: alsoGrant });
            }}
            onSecretConnect={(secret) => {
              const request = requestFor(secret, {
                thread_id: threadId,
                item_id: secret.id,
              });
              if (request !== null) connect(request);
            }}
            onSecretDecline={(itemId) => {
              answer(itemId, { decision: "declined" });
            }}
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
      {sheet}
      {refused && <Toast>That answer didn’t go through. Try again.</Toast>}
      {failed && <Toast>Your message didn’t send. Try again.</Toast>}
      <div className={styles.composer}>
        <Composer
          label="Message"
          placeholder={`Message the ${holder.name}…`}
          autoFocus={onDesktop()}
          onSend={send}
          onStop={running ? stop : undefined}
          onAttach={files.attach}
          attachments={files.attached}
          onDetach={files.detach}
        />
      </div>
    </section>
  );
}
