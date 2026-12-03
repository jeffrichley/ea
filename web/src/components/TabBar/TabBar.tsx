import { Icon } from "../Icon/Icon";
import { waiting, type NavProps } from "../nav";
import a11y from "../visuallyHidden.module.css";
import styles from "./TabBar.module.css";

/** The phone's bottom navigation. The page decides where it sits. */
export function TabBar<Id extends string>({
  label,
  tabs,
  current,
  onSelect,
}: NavProps<Id>) {
  return (
    <nav aria-label={label} className={styles.bar}>
      {tabs.map((tab) => {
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
            {waiting(tab) && (
              <>
                <span className={styles.count} aria-hidden="true">
                  {tab.count}
                </span>
                <span className={a11y.hidden}>{tab.count} waiting</span>
              </>
            )}
          </button>
        );
      })}
    </nav>
  );
}
