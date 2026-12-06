import { ConnectSection } from "../connect/ConnectSection";
import { NotificationsSection } from "./NotificationsSection";
import { SecretsSection } from "./secrets/SecretsSection";
import { FeaturesSection } from "./features/FeaturesSection";
import styles from "./SettingsView.module.css";

/**
 * Settings: one card per concern, each a self-contained section that loads and changes
 * its own data. A new concern (features, #143) is a new section component added here.
 */
export function SettingsView() {
  return (
    <div className={styles.view}>
      <h1 className={styles.heading}>Settings</h1>
      <NotificationsSection />
      <SecretsSection />
      <FeaturesSection />
      <ConnectSection />
    </div>
  );
}
