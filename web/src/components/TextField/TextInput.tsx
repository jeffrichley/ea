import type { InputHTMLAttributes } from "react";
import { FieldFrame, type FieldProps } from "./Field";
import { cx } from "../cx";
import styles from "./Field.module.css";

export type TextInputProps = FieldProps &
  Omit<InputHTMLAttributes<HTMLInputElement>, "id" | "className">;

export function TextInput({
  label,
  hideLabel,
  hint,
  error,
  type = "text",
  ...rest
}: TextInputProps) {
  return (
    <FieldFrame label={label} hideLabel={hideLabel} hint={hint} error={error}>
      {({ id, describedBy, invalid }) => (
        <input
          id={id}
          type={type}
          aria-describedby={describedBy}
          aria-invalid={invalid || undefined}
          className={cx(
            styles.control,
            styles.input,
            invalid && styles.invalid,
          )}
          {...rest}
        />
      )}
    </FieldFrame>
  );
}
