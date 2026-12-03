import type { Tab } from "./components/nav";
import { SideNav } from "./components/SideNav/SideNav";
import { TabBar } from "./components/TabBar/TabBar";
import { EmptyState } from "./components/EmptyState/EmptyState";
import { AgentsProvider } from "./items/agents";
import { useRoute, type TabId } from "./shell/route";
import { team } from "./threads/assistant";
import { LedgerView } from "./ledger/LedgerView";
import { ThreadsView } from "./threads/ThreadsView";
import styles from "./App.module.css";

const tabs: readonly Tab<TabId>[] = [
  { id: "home", label: "Home", icon: "home" },
  { id: "threads", label: "Threads", icon: "chat" },
  { id: "ledger", label: "Ledger", icon: "ledger" },
  { id: "settings", label: "Settings", icon: "settings" },
];

const placeholders: Record<Exclude<TabId, "threads" | "ledger">, string> = {
  home: "Home",
  settings: "Settings",
};

/** The shell: a sidebar on a desktop, a bottom tab bar on a phone, the tab between. */
export function App() {
  const [route, go] = useRoute();
  const select = (tab: TabId) => {
    go({ tab, threadId: null });
  };

  return (
    <AgentsProvider agents={team}>
      <div className={styles.shell}>
        <aside className={styles.side}>
          <p className={styles.brand}>ea</p>
          <SideNav
            label="Main"
            tabs={tabs}
            current={route.tab}
            onSelect={select}
          />
        </aside>
        <main className={styles.main}>
          {route.tab === "threads" ? (
            <ThreadsView
              threadId={route.threadId}
              onOpen={(threadId) => {
                go({ tab: "threads", threadId });
              }}
            />
          ) : route.tab === "ledger" ? (
            <LedgerView />
          ) : (
            <div className={styles.placeholder}>
              <EmptyState title={placeholders[route.tab]}>
                Coming soon. Threads is where the Assistant is today.
              </EmptyState>
            </div>
          )}
        </main>
        <div className={styles.bottom}>
          <TabBar
            label="Main"
            tabs={tabs}
            current={route.tab}
            onSelect={select}
          />
        </div>
      </div>
    </AgentsProvider>
  );
}
