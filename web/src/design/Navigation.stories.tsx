import { useState } from "react";
import { expect } from "storybook/test";
import preview from "../../.storybook/preview";
import { SideNav } from "../components/SideNav/SideNav";
import { TabBar } from "../components/TabBar/TabBar";
import type { Tab } from "../components/nav";
import styles from "./Navigation.stories.module.css";

const tabs: readonly Tab<"home" | "threads" | "ledger">[] = [
  { id: "home", label: "Home", icon: "home", count: 4 },
  { id: "threads", label: "Threads", icon: "chat" },
  { id: "ledger", label: "Ledger", icon: "ledger" },
];

function Navigation() {
  const [current, setCurrent] = useState<(typeof tabs)[number]["id"]>("home");
  return (
    <>
      <div className={styles.side}>
        <SideNav
          label="Main"
          tabs={tabs}
          current={current}
          onSelect={setCurrent}
        />
      </div>
      <div className={styles.bottom}>
        <TabBar
          label="Main"
          tabs={tabs}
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
