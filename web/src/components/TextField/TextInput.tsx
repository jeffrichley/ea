import type { InputHTMLAttributes } from "react";
import { FieldFrame, type FieldProps } from "./Field";
import styles from "./field.module.css";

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
          className={[styles.control, styles.input, invalid && styles.invalid]
            .filter(Boolean)
            .join(" ")}
          {...rest}
        />
      )}
    </FieldFrame>
  );
}
