import { useId, type ReactNode } from "react";
import { cx } from "../cx";
import a11y from "../visuallyHidden.module.css";
import styles from "./Field.module.css";

export interface FieldProps {
  /** Always given, so the control is named; `hideLabel` keeps it for screen readers only. */
  label: string;
  hideLabel?: boolean | undefined;
  hint?: string | undefined;
  /** Shown under the control, which is marked invalid while it is set. */
  error?: string | undefined;
}

interface FieldFrameProps extends FieldProps {
  children: (control: {
    id: string;
    describedBy: string | undefined;
    invalid: boolean;
  }) => ReactNode;
}

/** The label, hint and error shared by TextInput and TextArea. */
export function FieldFrame({
  label,
  hideLabel,
  hint,
  error,
  children,
}: FieldFrameProps) {
  const id = useId();
  const hintId = `${id}-hint`;
  const errorId = `${id}-error`;
  const describedBy =
    cx(error !== undefined && errorId, hint !== undefined && hintId) ||
    undefined;
  return (
    <div className={styles.field}>
      <label
        htmlFor={id}
        className={hideLabel === true ? a11y.hidden : styles.label}
      >
        {label}
      </label>
      {children({ id, describedBy, invalid: error !== undefined })}
      {hint !== undefined && (
        <p id={hintId} className={styles.hint}>
          {hint}
        </p>
      )}
      {error !== undefined && (
        <p id={errorId} className={styles.error}>
          {error}
        </p>
      )}
    </div>
  );
}
