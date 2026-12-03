import { Icon } from "../Icon/Icon";
import { countWords, hasCount, type NavProps } from "../nav";
import a11y from "../visuallyHidden.module.css";
import { cx } from "../cx";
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
          disabled={tab.disabled}
          className={styles.item}
          onClick={() => {
            onSelect(tab.id);
          }}
        >
          <Icon name={tab.icon} />
          <span>{tab.label}</span>
          {hasCount(tab) && (
            <>
              <span
                className={cx(
                  styles.count,
                  tab.countTone === "quiet" && styles.quiet,
                )}
                aria-hidden="true"
              >
                {tab.count}
              </span>
              <span className={a11y.hidden}>{countWords(tab)}</span>
            </>
          )}
        </button>
      ))}
    </nav>
  );
}
