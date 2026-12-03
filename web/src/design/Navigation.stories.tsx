import { useState } from "react";
import { expect } from "storybook/test";
import preview from "../../.storybook/preview";
import { SideNav } from "../components/SideNav/SideNav";
import { TabBar } from "../components/TabBar/TabBar";
import type { Tab } from "../components/nav";
import styles from "./Navigation.stories.module.css";

type Place = "home" | "threads" | "ledger" | "memory";

// As the prototype: the sidebar shows every place with tallies; the phone bar
// keeps the three you use and only the counts that wait on you.
const sideTabs: readonly Tab<Place>[] = [
  { id: "home", label: "Home", icon: "home", count: 5 },
  {
    id: "threads",
    label: "Threads",
    icon: "chat",
    count: 5,
    countTone: "quiet",
  },
  {
    id: "ledger",
    label: "Ledger",
    icon: "ledger",
    count: 9,
    countTone: "quiet",
  },
  { id: "memory", label: "Memory", icon: "memory", disabled: true },
];
const bottomTabs: readonly Tab<Place>[] = [
  { id: "home", label: "Home", icon: "home", count: 5 },
  { id: "threads", label: "Threads", icon: "chat", count: 5 },
  { id: "ledger", label: "Ledger", icon: "ledger" },
];

function Navigation() {
  const [current, setCurrent] = useState<Place>("home");
  return (
    <>
      <div className={styles.side}>
        <SideNav
          label="Main"
          tabs={sideTabs}
          current={current}
          onSelect={setCurrent}
        />
      </div>
      <div className={styles.bottom}>
        <TabBar
          label="Main"
          tabs={bottomTabs}
          current={current}
          onSelect={setCurrent}
        />
      </div>
    </>
  );
}

const meta = preview.meta({
  title: "Foundations/Navigation",
  component: Navigation,
  parameters: { layout: "fullscreen" },
});

// Switch the viewport: a bottom bar on Phone, a sidebar on Desktop.
export const Phone = meta.story({
  globals: { viewport: { value: "phone", isRotated: false } },
  play: async ({ canvas }) => {
    await expect(canvas.getAllByRole("navigation")).toHaveLength(1);
  },
});

export const Desktop = meta.story({
  globals: { viewport: { value: "desktop", isRotated: false } },
});
