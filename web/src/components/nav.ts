import type { IconName } from "./Icon/Icon";

/** One place the app can go: the same list feeds the phone's TabBar and the desktop SideNav. */
export interface Tab<Id extends string> {
  id: Id;
  label: string;
  icon: IconName;
  /** How many things are there. */
  count?: number;
  /**
   * `waiting` (amber, the default): they wait on you. `quiet` (violet): only a tally,
   * such as open jobs on the Ledger.
   */
  countTone?: "waiting" | "quiet";
  /** Shown but not yet reachable, such as a part of the app still to come. */
  disabled?: boolean;
}

export interface NavProps<Id extends string> {
  /** Names the navigation landmark. */
  label: string;
  tabs: readonly Tab<Id>[];
  current: Id;
  onSelect: (id: Id) => void;
}

export function hasCount(tab: Tab<string>): boolean {
  return tab.count !== undefined && tab.count > 0;
}

/** What a screen reader hears after the tab's name. */
export function countWords(tab: Tab<string>): string {
  return `${String(tab.count)} ${tab.countTone === "quiet" ? "open" : "waiting"}`;
}
