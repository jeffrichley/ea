import { useEffect, useId, useRef, type ReactNode } from "react";
import { Icon } from "../Icon/Icon";
import styles from "./Sheet.module.css";

export interface SheetProps {
  open: boolean;
  /** Called on Escape, the close button, or a click on the scrim. The parent closes it. */
  onClose: () => void;
  title: string;
  description?: string;
  children?: ReactNode;
}

/** A modal panel from the right edge (full width on a phone), over a blurred scrim. */
export function Sheet({
  open,
  onClose,
  title,
  description,
  children,
}: SheetProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const descriptionId = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (dialog === null) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      className={styles.sheet}
      aria-labelledby={titleId}
      aria-describedby={description === undefined ? undefined : descriptionId}
      // Escape is caught on keydown so it reaches onClose however the key is sent;
      // preventing it stops the browser's own cancel. `cancel` still covers the rest
      // (a phone's back gesture).
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          onClose();
        }
      }}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className={styles.panel}>
        <button type="button" className={styles.close} onClick={onClose}>
          <Icon name="close" label="Close" />
        </button>
        <h2 id={titleId} className={styles.title}>
          {title}
        </h2>
        {description !== undefined && (
          <p id={descriptionId} className={styles.description}>
            {description}
          </p>
        )}
        {children}
      </div>
    </dialog>
  );
}
