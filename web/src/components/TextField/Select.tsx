import type { SelectHTMLAttributes } from "react";
import { FieldFrame, type FieldProps } from "./Field";
import { cx } from "../cx";
import styles from "./Field.module.css";

export type SelectProps = FieldProps &
  Omit<SelectHTMLAttributes<HTMLSelectElement>, "id" | "className">;

/** One choice from a list too long for radios: the browser's own picker, styled like TextInput. */
export function Select({
  label,
  hideLabel,
  hint,
  error,
  children,
  ...rest
}: SelectProps) {
  return (
    <FieldFrame label={label} hideLabel={hideLabel} hint={hint} error={error}>
      {({ id, describedBy, invalid }) => (
        <select
          id={id}
          aria-describedby={describedBy}
          aria-invalid={invalid || undefined}
          className={cx(
            styles.control,
            styles.input,
            invalid && styles.invalid,
          )}
          {...rest}
        >
          {children}
        </select>
      )}
    </FieldFrame>
  );
}
