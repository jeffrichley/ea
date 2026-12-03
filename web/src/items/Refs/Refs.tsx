import { Icon, type IconName } from "../../components/Icon/Icon";
import type { Attachment, Ref } from "../types";
import styles from "./Refs.module.css";

const refKinds: Record<Ref["kind"], { icon: IconName; label: string }> = {
  task: { icon: "ledger", label: "Task" },
  thread: { icon: "chat", label: "Thread" },
  memory: { icon: "memory", label: "Memory" },
  file: { icon: "clip", label: "File" },
  url: { icon: "arrow", label: "Link" },
};

/** What an item points at, as a row of chips. Nothing when there is nothing. */
export function Refs({ refs }: { refs: readonly Ref[] }) {
  if (refs.length === 0) return null;
  return (
    <ul className={styles.row} aria-label="Refs">
      {refs.map((ref) => (
        <li key={`${ref.kind}:${ref.id}`} className={styles.chip}>
          <Icon
            name={refKinds[ref.kind].icon}
            label={refKinds[ref.kind].label}
          />
          {ref.label}
        </li>
      ))}
    </ul>
  );
}

function size(bytes: number): string {
  if (bytes < 1024) return `${String(bytes)} B`;
  if (bytes < 1024 * 1024) return `${String(Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** Files posted with a message. Nothing when there are none. */
export function Attachments({
  attachments,
}: {
  attachments: readonly Attachment[];
}) {
  if (attachments.length === 0) return null;
  return (
    <ul className={styles.files} aria-label="Attachments">
      {attachments.map((file) => (
        <li key={file.id} className={styles.file}>
          <Icon name="clip" />
          {file.url === undefined ? (
            <span className={styles.name}>{file.name}</span>
          ) : (
            <a
              className={styles.name}
              href={file.url}
              target="_blank"
              rel="noreferrer"
            >
              {file.name}
            </a>
          )}
          <small className={styles.size}>{size(file.size_bytes)}</small>
        </li>
      ))}
    </ul>
  );
}
