import type { IconName } from "./Icon/Icon";

/** One place the app can go: the same list feeds the phone's TabBar and the desktop SideNav. */
export interface Tab<Id extends string> {
  id: Id;
  label: string;
  icon: IconName;
  /** Things waiting on you there; shown as an amber count. */
  count?: number;
}

export interface NavProps<Id extends string> {
  /** Names the navigation landmark. */
  label: string;
  tabs: readonly Tab<Id>[];
  current: Id;
  onSelect: (id: Id) => void;
}

export function waiting(tab: Tab<string>): boolean {
  return tab.count !== undefined && tab.count > 0;
}
