import { useState } from "react";
import { Icon } from "../Icon/Icon";
import styles from "./Composer.module.css";

export interface ComposerProps {
  /** Names the text box for a screen reader. */
  label: string;
  placeholder?: string;
  /** The agent a message goes to, shown as "@Name" before the text. */
  to?: string | undefined;
  /** Called with the trimmed text on Enter or Send; never with an empty message. */
  onSend: (text: string) => void;
  /** Shows the attach button. */
  onAttach?: (() => void) | undefined;
  /** Shows the talk button. */
  onVoice?: (() => void) | undefined;
}

/**
 * Where you write to the team: Home's ask bar and a thread's composer. On a narrow
 * column only Send stays; attach and talk give it the room.
 */
export function Composer({
  label,
  placeholder,
  to,
  onSend,
  onAttach,
  onVoice,
}: ComposerProps) {
  const [text, setText] = useState("");
  return (
    <form
      className={styles.composer}
      onSubmit={(event) => {
        event.preventDefault();
        const message = text.trim();
        if (message === "") return;
        onSend(message);
        setText("");
      }}
    >
      <div className={styles.bar}>
        {to !== undefined && <span className={styles.to}>@{to}</span>}
        <input
          className={styles.input}
          aria-label={label}
          placeholder={placeholder}
          autoComplete="off"
          value={text}
          onChange={(event) => {
            setText(event.target.value);
          }}
        />
        {onAttach !== undefined && (
          <button type="button" className={styles.extra} onClick={onAttach}>
            <Icon name="clip" label="Attach" />
          </button>
        )}
        {onVoice !== undefined && (
          <button type="button" className={styles.extra} onClick={onVoice}>
            <Icon name="mic" label="Talk" />
          </button>
        )}
        <button type="submit" className={styles.send}>
          <Icon name="arrow" label="Send" />
        </button>
      </div>
    </form>
  );
}
