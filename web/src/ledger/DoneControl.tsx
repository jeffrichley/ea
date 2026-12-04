import { useState } from "react";
import { closeTask, type TaskOut } from "../api/client";
import { Button } from "../components/Button/Button";
import { TextArea } from "../components/TextField/TextArea";
import { useAgent } from "../items/agents";
import styles from "./DoneControl.module.css";

/**
 * Done on a task assigned to the principal. It reveals an optional note, which goes to
 * the agent that asked for the task; with no note the agent is still told it is done.
 * `onClosed` runs once the daemon has closed it, to ask again for what the view shows.
 */
export function DoneControl({
  task,
  onClosed,
}: {
  task: TaskOut;
  onClosed: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState(false);
  const requester = useAgent(task.requester).name;

  if (!open) {
    return (
      <Button
        size="sm"
        onClick={() => {
          setOpen(true);
        }}
      >
        Done
      </Button>
    );
  }

  const send = () => {
    setBusy(true);
    setRefused(false);
    const text = note.trim();
    closeTask(task.id, text === "" ? null : text).then(
      () => {
        setBusy(false);
        onClosed();
      },
      () => {
        setBusy(false);
        setRefused(true);
        onClosed();
      },
    );
  };

  return (
    <div className={styles.control}>
      <TextArea
        label={`Note for ${requester} (optional)`}
        focusOnMount
        value={note}
        onChange={(event) => {
          setNote(event.target.value);
        }}
      />
      <div className={styles.actions}>
        <Button size="sm" disabled={busy} onClick={send}>
          Mark done
        </Button>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => {
            setOpen(false);
          }}
        >
          Cancel
        </Button>
      </div>
      {refused && (
        <p role="alert" className={styles.problem}>
          That didn’t go through. Try again.
        </p>
      )}
    </div>
  );
}
