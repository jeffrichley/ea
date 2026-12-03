import { useId } from "react";
import { Badge } from "../Badge/Badge";
import styles from "./ChoiceGroup.module.css";

export interface Choice<Value extends string> {
  value: Value;
  label: string;
  /** A line under the label: where the option came from, what it means. */
  detail?: string;
}

export interface ChoiceGroupProps<Value extends string> {
  /** Names the group for a screen reader. */
  label: string;
  options: readonly Choice<Value>[];
  /** Nothing chosen yet when left out. */
  value?: Value | undefined;
  onChange: (value: Value) => void;
  /** The option the asker recommends, marked with a badge that is part of its name. */
  recommended?: Value | undefined;
}

/** One answer of a few, each a card with room for a line of detail. */
export function ChoiceGroup<Value extends string>({
  label,
  options,
  value,
  onChange,
  recommended,
}: ChoiceGroupProps<Value>) {
  const name = useId();
  return (
    <div role="radiogroup" aria-label={label} className={styles.group}>
      {options.map((option) => (
        <label key={option.value} className={styles.choice}>
          <input
            type="radio"
            name={name}
            value={option.value}
            checked={option.value === value}
            className={styles.radio}
            onChange={() => {
              onChange(option.value);
            }}
          />
          <span>
            <span className={styles.optionLabel}>
              {option.label}
              {option.value === recommended && (
                <>
                  {/* Keeps the accessible name "… Recommended", not "…Recommended". */}{" "}
                  <Badge tone="accent">Recommended</Badge>
                </>
              )}
            </span>
            {option.detail !== undefined && (
              <small className={styles.detail}>{option.detail}</small>
            )}
          </span>
        </label>
      ))}
    </div>
  );
}
