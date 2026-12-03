import type { TextareaHTMLAttributes } from "react";
import { FieldFrame, type FieldProps } from "./Field";
import { cx } from "../cx";
import styles from "./Field.module.css";

export type TextAreaProps = FieldProps &
  Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, "id" | "className">;

export function TextArea({
  label,
  hideLabel,
  hint,
  error,
  rows = 3,
  ...rest
}: TextAreaProps) {
  return (
    <FieldFrame label={label} hideLabel={hideLabel} hint={hint} error={error}>
      {({ id, describedBy, invalid }) => (
        <textarea
          id={id}
          rows={rows}
          aria-describedby={describedBy}
          aria-invalid={invalid || undefined}
          className={cx(
            styles.control,
            styles.textarea,
            invalid && styles.invalid,
          )}
          {...rest}
        />
      )}
    </FieldFrame>
  );
}
