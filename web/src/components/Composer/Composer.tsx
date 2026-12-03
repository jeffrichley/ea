import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Icon } from "../Icon/Icon";
import styles from "./Composer.module.css";

/** A file attached to the message being written, as far along as its upload is. */
export interface PendingAttachment {
  key: string;
  name: string;
  state: "uploading" | "ready" | "failed";
}

export interface ComposerProps {
  /** Names the text box for a screen reader. */
  label: string;
  placeholder?: string;
  /** The agent a message goes to, shown as "@Name" before the text. */
  to?: string | undefined;
  /** Called with the trimmed text on Enter or Send; never with an empty message. */
  onSend: (text: string) => void;
  /** Shows the attach button; called with the files picked. */
  onAttach?: ((files: File[]) => void) | undefined;
  /** The files attached so far, shown under the bar. */
  attachments?: readonly PendingAttachment[] | undefined;
  /** Called to take an attached file off the message. */
  onDetach?: ((key: string) => void) | undefined;
  /** Shows the talk button. */
  onVoice?: (() => void) | undefined;
  /** Put the cursor in the box when it appears. */
  autoFocus?: boolean;
  /** While a reply is being written: Stop takes Send's place until you type. */
  onStop?: (() => void) | undefined;
}

/**
 * Where you write to the team: Home's ask bar and a thread's composer. The text box
 * grows as lines wrap, up to a few lines, then scrolls. On a narrow column only Send
 * stays; attach and talk give it the room.
 */
export function Composer({
  label,
  placeholder,
  to,
  onSend,
  onAttach,
  attachments = [],
  onDetach,
  onVoice,
  autoFocus = false,
  onStop,
}: ComposerProps) {
  const [text, setText] = useState("");
  const picker = useRef<HTMLInputElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (autoFocus) box.current?.focus();
  }, [autoFocus]);
  // Grow with the text as lines wrap; the stylesheet's max-height caps it, then it scrolls.
  useLayoutEffect(() => {
    const el = box.current;
    if (el === null) return;
    el.style.height = "auto";
    el.style.height = `${String(el.scrollHeight)}px`;
  }, [text]);
  const uploading = attachments.some((a) => a.state === "uploading");
  const ready = attachments.some((a) => a.state === "ready");
  return (
    <form
      className={styles.composer}
      onSubmit={(event) => {
        event.preventDefault();
        const message = text.trim();
        if ((message === "" && !ready) || uploading) return;
        onSend(message);
        setText("");
      }}
    >
      <div className={styles.bar}>
        {attachments.length > 0 && (
          <ul className={styles.pending} aria-label="Attached">
            {attachments.map((file) => (
              <li
                key={file.key}
                className={styles.file}
                data-state={file.state}
              >
                <span className={styles.fileName}>{file.name}</span>
                {file.state !== "ready" && (
                  <small>
                    {file.state === "uploading"
                      ? "Uploading…"
                      : "Didn’t upload"}
                  </small>
                )}
                {onDetach !== undefined && (
                  <button
                    type="button"
                    className={styles.detach}
                    onClick={() => {
                      onDetach(file.key);
                    }}
                  >
                    <Icon name="close" label={`Remove ${file.name}`} />
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
        {to !== undefined && <span className={styles.to}>@{to}</span>}
        <textarea
          ref={box}
          className={styles.input}
          aria-label={label}
          placeholder={placeholder}
          autoComplete="off"
          rows={1}
          value={text}
          onChange={(event) => {
            setText(event.target.value);
          }}
          onKeyDown={(event) => {
            // Enter sends; Shift+Enter starts a new line; Enter that ends an IME word does neither.
            if (event.key !== "Enter" || event.shiftKey) return;
            if (event.nativeEvent.isComposing) return;
            event.preventDefault();
            event.currentTarget.form?.requestSubmit();
          }}
        />
        {onAttach !== undefined && (
          <>
            <input
              ref={picker}
              type="file"
              multiple
              hidden
              aria-label="Files to attach"
              onChange={(event) => {
                const files = Array.from(event.target.files ?? []);
                event.target.value = "";
                if (files.length > 0) onAttach(files);
              }}
            />
            <button
              type="button"
              className={styles.attach}
              onClick={() => picker.current?.click()}
            >
              <Icon name="clip" label="Attach" />
            </button>
          </>
        )}
        {onVoice !== undefined && (
          <button type="button" className={styles.extra} onClick={onVoice}>
            <Icon name="mic" label="Talk" />
          </button>
        )}
        {onStop !== undefined && text.trim() === "" && !ready ? (
          <button type="button" className={styles.send} onClick={onStop}>
            <Icon name="stop" label="Stop" />
          </button>
        ) : (
          <button type="submit" className={styles.send} disabled={uploading}>
            <Icon name="arrow" label="Send" />
          </button>
        )}
      </div>
    </form>
  );
}
