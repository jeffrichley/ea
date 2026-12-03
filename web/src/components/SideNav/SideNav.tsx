import { Icon } from "../Icon/Icon";
import { waiting, type NavProps } from "../nav";
import a11y from "../visuallyHidden.module.css";
import styles from "./SideNav.module.css";

/** The desktop sidebar's navigation: the TabBar's places, stacked. */
export function SideNav<Id extends string>({
  label,
  tabs,
  current,
  onSelect,
}: NavProps<Id>) {
  return (
    <nav aria-label={label} className={styles.nav}>
      {tabs.map((tab) => (
        <button
          key={tab.id}
          type="button"
          aria-current={tab.id === current ? "page" : undefined}
          className={styles.item}
          onClick={() => {
            onSelect(tab.id);
          }}
        >
          <Icon name={tab.icon} />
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
      ))}
    </nav>
  );
}
