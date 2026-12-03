import type { UnknownItem } from "../types";
import styles from "./GistItem.module.css";

/**
 * An item this PWA can't draw, from a newer daemon or of a type it predates: its gist,
 * which every item carries, so the thread still reads.
 */
export function GistItem({ item }: { item: UnknownItem }) {
  return (
    <p className={styles.gist}>
      {item.gist}
      <small className={styles.why}>Update the app to see this in full.</small>
    </p>
  );
}
