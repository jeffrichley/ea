import { useEffect, useRef, type TextareaHTMLAttributes } from "react";
import { FieldFrame, type FieldProps } from "./Field";
import { cx } from "../cx";
import styles from "./Field.module.css";

export type TextAreaProps = FieldProps &
  Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, "id" | "className"> & {
    /** Put the cursor at the end of the text when the box appears. */
    focusOnMount?: boolean;
  };

export function TextArea({
  label,
  hideLabel,
  hint,
  error,
  rows = 3,
  focusOnMount = false,
  ...rest
}: TextAreaProps) {
  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    const el = box.current;
    if (!focusOnMount || el === null) return;
    el.focus();
    el.setSelectionRange(el.value.length, el.value.length);
  }, [focusOnMount]);
  return (
    <FieldFrame label={label} hideLabel={hideLabel} hint={hint} error={error}>
      {({ id, describedBy, invalid }) => (
        <textarea
          ref={box}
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
