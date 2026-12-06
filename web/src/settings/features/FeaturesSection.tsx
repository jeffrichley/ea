import { useCallback, useEffect, useState } from "react";
import { listFeatures, setFeature, type FeatureOut } from "../../api/client";
import { Card } from "../../components/Card/Card";
import { SectionHeader } from "../../components/SectionHeader/SectionHeader";
import { Toast } from "../../components/Toast/Toast";
import { FeatureRow, type FeatureRowProps } from "./FeatureRow";
import styles from "./Features.module.css";

/** Settings: which integrations the agents may use, and what each still needs. */
export function FeaturesSection() {
  const [features, setFeatures] = useState<FeatureOut[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    listFeatures(controller.signal).then(setFeatures, () => {
      if (!controller.signal.aborted) setFailed(true);
    });
    return () => {
      controller.abort();
    };
  }, []);

  const change = useCallback((name: string, on: boolean) => {
    setFailed(false);
    setBusy(name);
    setFeature(name, on)
      .then(
        (next) => {
          setFeatures(
            (all) => all?.map((f) => (f.name === next.name ? next : f)) ?? null,
          );
        },
        () => {
          setFailed(true);
        },
      )
      .finally(() => {
        setBusy(null);
      });
  }, []);

  return (
    <Card as="section">
      <SectionHeader title="Features" />
      <p className={styles.hint}>
        What the agents may reach for: mail, calendar, drive. A feature that
        needs a step stays pending until it is connected.
      </p>
      <div className={styles.list}>
        {features?.map((f) => (
          <FeatureRow
            key={f.name}
            name={f.name}
            state={f.state as FeatureRowProps["state"]}
            missing={f.missing ?? null}
            busy={busy === f.name}
            onToggle={(on) => {
              change(f.name, on);
            }}
            onRecheck={() => {
              change(f.name, true);
            }}
          />
        ))}
      </div>
      {failed ? <Toast>Couldn't reach features. Try again.</Toast> : null}
    </Card>
  );
}
