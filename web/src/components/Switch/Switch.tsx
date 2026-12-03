import { useId } from "react";
import styles from "./Switch.module.css";

export interface SwitchProps {
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
}

/** An on/off setting, its label beside it; the whole row flips it. */
export function Switch({
  label,
  checked,
  onChange,
  disabled = false,
}: SwitchProps) {
  const id = useId();
  return (
    <div className={styles.row}>
      <label htmlFor={id} className={styles.label}>
        {label}
      </label>
      <button
        id={id}
        type="button"
        role="switch"
        aria-checked={checked}
        disabled={disabled}
        className={styles.track}
        onClick={() => {
          onChange(!checked);
        }}
      />
    </div>
  );
}
