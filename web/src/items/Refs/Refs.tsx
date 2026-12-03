import { Icon, type IconName } from "../../components/Icon/Icon";
import type { Attachment, Ref } from "../types";
import styles from "./Refs.module.css";

const refIcon: Record<Ref["kind"], IconName> = {
  task: "ledger",
  thread: "chat",
  memory: "memory",
  file: "clip",
  url: "arrow",
};

const refKind: Record<Ref["kind"], string> = {
  task: "Task",
  thread: "Thread",
  memory: "Memory",
  file: "File",
  url: "Link",
};

/** What an item points at, as a row of chips. Nothing when there is nothing. */
export function Refs({ refs }: { refs: readonly Ref[] }) {
  if (refs.length === 0) return null;
  return (
    <ul className={styles.row} aria-label="Refs">
      {refs.map((ref) => (
        <li key={`${ref.kind}:${ref.id}`} className={styles.chip}>
          <Icon name={refIcon[ref.kind]} label={refKind[ref.kind]} />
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
          <span className={styles.name}>{file.name}</span>
          <small className={styles.size}>{size(file.size_bytes)}</small>
        </li>
      ))}
    </ul>
  );
}
