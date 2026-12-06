import { Button } from "../components/Button/Button";
import styles from "./Connect.module.css";

export interface RecoveryKeyProps {
  recoveryKey: string;
  /** What made the vault, finishing "...made your vault": "Saving the client". */
  cause: string;
  onSaved: () => void;
}

/** A new vault's recovery key, shown once; the principal confirms it is written down. */
export function RecoveryKey({ recoveryKey, cause, onSaved }: RecoveryKeyProps) {
  return (
    <>
      <p className={styles.hint}>
        {cause} made your vault. This recovery key opens it if the key file is
        lost. It is shown once: write it down somewhere safe.
      </p>
      <p className={styles.key}>{recoveryKey}</p>
      <div className={styles.actions}>
        <Button onClick={onSaved}>I&rsquo;ve saved it</Button>
      </div>
    </>
  );
}
