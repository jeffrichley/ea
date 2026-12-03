import { Icon, type IconName } from "../Icon/Icon";
import styles from "./TabBar.module.css";

export interface Tab<Id extends string> {
  id: Id;
  label: string;
  icon: IconName;
  /** Things waiting on you there; shown as an amber count. */
  count?: number;
}

export interface TabBarProps<Id extends string> {
  /** Names the navigation landmark. */
  label: string;
  tabs: readonly Tab<Id>[];
  current: Id;
  onSelect: (id: Id) => void;
}

/** The phone's bottom navigation. The page decides where it sits. */
export function TabBar<Id extends string>({
  label,
  tabs,
  current,
  onSelect,
}: TabBarProps<Id>) {
  return (
    <nav aria-label={label} className={styles.bar}>
      {tabs.map((tab) => {
        const waiting = tab.count !== undefined && tab.count > 0;
        return (
          <button
            key={tab.id}
            type="button"
            aria-current={tab.id === current ? "page" : undefined}
            className={styles.tab}
            onClick={() => {
              onSelect(tab.id);
            }}
          >
            <Icon name={tab.icon} size="lg" />
            <span>{tab.label}</span>
            {waiting && (
              <>
                <span className={styles.count} aria-hidden="true">
                  {tab.count}
                </span>
                <span className={styles.hidden}>{tab.count} waiting</span>
              </>
            )}
          </button>
        );
      })}
    </nav>
  );
}
