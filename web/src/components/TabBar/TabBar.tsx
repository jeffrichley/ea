import { Icon } from "../Icon/Icon";
import { countWords, hasCount, type NavProps } from "../nav";
import a11y from "../visuallyHidden.module.css";
import { cx } from "../cx";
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
            disabled={tab.disabled}
            className={styles.tab}
            onClick={() => {
              onSelect(tab.id);
            }}
          >
            <Icon name={tab.icon} size="lg" />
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
        );
      })}
    </nav>
  );
}
