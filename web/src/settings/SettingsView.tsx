import { useEffect, useState } from "react";
import { Card } from "../components/Card/Card";
import { SectionHeader } from "../components/SectionHeader/SectionHeader";
import { Switch } from "../components/Switch/Switch";
import { Toast } from "../components/Toast/Toast";
import { ConnectSection } from "../connect/ConnectSection";
import { FeaturesSection } from "./features/FeaturesSection";
import { disablePush, enablePush, pushState, type PushState } from "./push";
import styles from "./SettingsView.module.css";

const notes: Partial<Record<PushState, string>> = {
  unsupported:
    "This browser can't receive push. On an iPhone, add ea to your Home Screen and open it from there.",
  "no-worker":
    "Push needs the installed app build; it is off in the dev server.",
  blocked:
    "Notifications are blocked for ea in this browser. Allow them in the browser's site settings, then come back.",
};

/** Settings: each device chooses whether ea may reach it. */
export function SettingsView() {
  const [state, setState] = useState<PushState>("checking");
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let current = true;
    void pushState().then((s) => {
      if (current) setState(s);
    });
    return () => {
      current = false;
    };
  }, []);

  const toggle = (on: boolean) => {
    setFailed(false);
    (on ? enablePush() : disablePush()).then(setState, () => {
      setFailed(true);
    });
  };

  const usable = state === "on" || state === "off";
  return (
    <div className={styles.view}>
      <h1 className={styles.heading}>Settings</h1>
      <Card as="section">
        <SectionHeader title="Notifications on this device" />
        <p className={styles.hint}>
          Approvals, choices, failures and threads an agent opens reach you
          here. Progress never does.
        </p>
        <Switch
          label="Push notifications"
          checked={state === "on"}
          disabled={!usable}
          onChange={toggle}
        />
        {notes[state] ? <p className={styles.note}>{notes[state]}</p> : null}
      </Card>
      <FeaturesSection />
      <ConnectSection />
      {failed ? <Toast>Couldn't change push. Try again.</Toast> : null}
    </div>
  );
}
