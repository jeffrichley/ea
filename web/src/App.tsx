import type { Tab } from "./components/nav";
import { SideNav } from "./components/SideNav/SideNav";
import { TabBar } from "./components/TabBar/TabBar";
import { ConnectReturn } from "./connect/ConnectReturn";
import { AgentsProvider } from "./items/agents";
import { useRoute, type TabId } from "./shell/route";
import { team } from "./threads/assistant";
import { HomeView } from "./home/HomeView";
import { LedgerView } from "./ledger/LedgerView";
import { MemoryView } from "./memory/MemoryView";
import { SettingsView } from "./settings/SettingsView";
import { ThreadsView } from "./threads/ThreadsView";
import styles from "./App.module.css";

const tabs: readonly Tab<TabId>[] = [
  { id: "home", label: "Home", icon: "home" },
  { id: "threads", label: "Threads", icon: "chat" },
  { id: "ledger", label: "Ledger", icon: "ledger" },
  { id: "memory", label: "Memory", icon: "memory" },
  { id: "settings", label: "Settings", icon: "settings" },
];

/** The shell: a sidebar on a desktop, a bottom tab bar on a phone, the tab between. */
export function App() {
  const [route, go] = useRoute();
  const select = (tab: TabId) => {
    go({ tab, threadId: null });
  };

  return (
    <AgentsProvider agents={team}>
      <ConnectReturn />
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
          ) : route.tab === "memory" ? (
            <MemoryView />
          ) : route.tab === "home" ? (
            <HomeView go={go} />
          ) : (
            <SettingsView />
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
