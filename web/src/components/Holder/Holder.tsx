import { useEffect, useId, useRef, useState } from "react";
import { AgentAvatar } from "../AgentAvatar/AgentAvatar";
import type { Agent } from "../agent";
import { Button } from "../Button/Button";
import styles from "./Holder.module.css";

export interface HolderProps {
  /** The agent holding the thread now. */
  holder: Agent;
  /** The whole team; the menu offers everyone but the holder. */
  agents: readonly Agent[];
  onHandTo: (agentId: string) => void;
}

/** Who holds a thread, and the menu that hands it to someone else. */
export function Holder({ holder, agents, onHandTo }: HolderProps) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const menuId = useId();
  const others = agents.filter((agent) => agent.id !== holder.id);

  const close = () => {
    setOpen(false);
    trigger.current?.focus();
  };

  useEffect(() => {
    if (!open) return;
    root.current?.querySelector<HTMLButtonElement>("[role=menuitem]")?.focus();
    const outside = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", outside);
    return () => {
      document.removeEventListener("pointerdown", outside);
    };
  }, [open]);

  return (
    <div ref={root} className={styles.holder}>
      <span className={styles.heading}>Held by</span>
      <AgentAvatar
        name={holder.name}
        icon={holder.icon}
        palette={holder.palette}
        status={holder.status ?? "none"}
        size="sm"
      />
      <div className={styles.who}>
        <b className={styles.name}>{holder.name}</b>
        <small className={styles.area}>{holder.area}</small>
      </div>
      <div className={styles.swap}>
        <Button
          ref={trigger}
          variant="ghost"
          size="sm"
          aria-haspopup="menu"
          aria-expanded={open}
          aria-controls={open ? menuId : undefined}
          onClick={() => {
            setOpen(!open);
          }}
        >
          Hand to… <span aria-hidden="true">▾</span>
        </Button>
        {open && (
          <div
            id={menuId}
            role="menu"
            aria-label="Who should hold this thread?"
            className={styles.menu}
            onKeyDown={(event) => {
              if (event.key === "Escape") {
                event.preventDefault();
                close();
                return;
              }
              if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
              event.preventDefault();
              const items = [
                ...event.currentTarget.querySelectorAll<HTMLButtonElement>(
                  "[role=menuitem]",
                ),
              ];
              const at = items.indexOf(
                document.activeElement as HTMLButtonElement,
              );
              const step = event.key === "ArrowDown" ? 1 : -1;
              items[(at + step + items.length) % items.length]?.focus();
            }}
          >
            <p className={styles.menuTitle} aria-hidden="true">
              Who should hold this thread?
            </p>
            {others.map((agent) => (
              <button
                key={agent.id}
                type="button"
                role="menuitem"
                className={styles.item}
                onClick={() => {
                  onHandTo(agent.id);
                  close();
                }}
              >
                <AgentAvatar
                  name={agent.name}
                  icon={agent.icon}
                  palette={agent.palette}
                  size="sm"
                />
                <span>
                  <b className={styles.name}>{agent.name}</b>
                  <small className={styles.area}>{agent.area}</small>
                </span>
              </button>
            ))}
            <p className={styles.fine}>
              They get a short brief and can read the whole thread.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
