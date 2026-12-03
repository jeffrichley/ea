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
      <AgentAvatar {...holder} size="sm" />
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
            setOpen((wasOpen) => !wasOpen);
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
              const items = [
                ...event.currentTarget.querySelectorAll<HTMLButtonElement>(
                  "[role=menuitem]",
                ),
              ];
              const at = items.indexOf(
                document.activeElement as HTMLButtonElement,
              );
              const focusAt = (index: number) => {
                event.preventDefault();
                items[(index + items.length) % items.length]?.focus();
              };
              switch (event.key) {
                case "Escape":
                  event.preventDefault();
                  close();
                  break;
                case "Tab":
                  setOpen(false);
                  break;
                case "ArrowDown":
                  focusAt(at + 1);
                  break;
                case "ArrowUp":
                  focusAt(at - 1);
                  break;
                case "Home":
                  focusAt(0);
                  break;
                case "End":
                  focusAt(items.length - 1);
                  break;
              }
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
                tabIndex={-1}
                className={styles.item}
                onClick={() => {
                  onHandTo(agent.id);
                  close();
                }}
              >
                <AgentAvatar {...agent} status="none" size="sm" />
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
