import { useState } from "react";
import { closeTask, type TaskOut } from "../api/client";
import { Button } from "../components/Button/Button";
import { TextArea } from "../components/TextField/TextArea";
import { useAgent } from "../items/agents";
import styles from "./DoneControl.module.css";

/**
 * Mark done on a task assigned to the principal. The optional note is always there; it
 * goes to the agent that asked for the task, and with no note the agent is still told it
 * is done. Enter in the note sends it (Shift+Enter breaks the line). A refusal is shown
 * beside the control and the typed note stays. `onClosed` runs once the daemon has
 * closed the task, to ask again for what the view shows.
 */
export function DoneControl({
  task,
  onClosed,
}: {
  task: TaskOut;
  onClosed: () => void;
}) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState(false);
  const requester = useAgent(task.requester).name;

  const send = () => {
    if (busy) return;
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
      },
    );
  };

  return (
    <div className={styles.control}>
      <div className={styles.row}>
        <div className={styles.note}>
          <TextArea
            label={`Note for ${requester} (optional)`}
            hideLabel
            placeholder={`Note for ${requester} (optional)`}
            rows={1}
            value={note}
            onChange={(event) => {
              setNote(event.target.value);
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                send();
              }
            }}
          />
        </div>
        <Button disabled={busy} onClick={send}>
          Mark done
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
