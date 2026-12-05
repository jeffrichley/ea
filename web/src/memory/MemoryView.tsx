import { useMemo, useState, type KeyboardEvent } from "react";
import type { GraphOut } from "../api/client";
import { Badge } from "../components/Badge/Badge";
import { Card } from "../components/Card/Card";
import { EmptyState } from "../components/EmptyState/EmptyState";
import { SegmentedControl } from "../components/SegmentedControl/SegmentedControl";
import { dayTime } from "../items/time";
import { layoutGraph } from "./layout";
import { useGraph } from "./useGraph";
import styles from "./MemoryView.module.css";

type Node = GraphOut["nodes"][number];
type Edge = GraphOut["edges"][number];

const ALL = "";
const SHORT = 18;

function short(label: string): string {
  return label.length > SHORT ? `${label.slice(0, SHORT - 1)}…` : label;
}

function describe(node: Node, withAgent: boolean): string {
  const base = `${node.label}, ${node.kind} ${node.type}`;
  const state = node.current ? "" : ", no longer current";
  return withAgent ? `${base}, ${node.agent}${state}` : `${base}${state}`;
}

function NodeShape({
  node,
  at,
  selected,
  withAgent,
  onSelect,
}: {
  node: Node;
  at: { x: number; y: number };
  selected: boolean;
  withAgent: boolean;
  onSelect: () => void;
}) {
  const onKey = (event: KeyboardEvent) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      onSelect();
    }
  };
  return (
    <g
      role="button"
      tabIndex={0}
      aria-label={describe(node, withAgent)}
      aria-pressed={selected}
      className={styles.node}
      data-type={node.type}
      data-current={node.current}
      data-selected={selected}
      transform={`translate(${String(at.x)} ${String(at.y)})`}
      onClick={onSelect}
      onKeyDown={onKey}
    >
      <circle r={22} className={styles.hit} />
      {node.type === "entity" ? (
        <circle r={10} className={styles.shape} />
      ) : (
        <rect
          x={-8}
          y={-8}
          width={16}
          height={16}
          rx={3}
          className={styles.shape}
        />
      )}
      <text
        y={26}
        textAnchor="middle"
        className={styles.label}
        aria-hidden="true"
      >
        {short(node.label)}
      </text>
    </g>
  );
}

function Connections({
  node,
  graph,
  onSelect,
}: {
  node: Node;
  graph: GraphOut;
  onSelect: (id: string) => void;
}) {
  const byId = new Map(graph.nodes.map((n) => [n.id, n]));
  const rows = graph.edges.flatMap((edge: Edge) => {
    if (edge.from === node.id) {
      const other = byId.get(edge.to);
      return other ? [{ edge, other, out: true }] : [];
    }
    if (edge.to === node.id) {
      const other = byId.get(edge.from);
      return other ? [{ edge, other, out: false }] : [];
    }
    return [];
  });
  if (rows.length === 0) return null;
  return (
    <section aria-label="Links" className={styles.links}>
      <h3 className={styles.sub}>Links</h3>
      <ul className={styles.linkList}>
        {rows.map(({ edge, other, out }) => (
          <li key={`${edge.from}|${edge.type}|${edge.to}`}>
            <span className={styles.edgeType}>
              {out ? edge.type : `${edge.type} (from)`}
            </span>{" "}
            <button
              type="button"
              className={styles.jump}
              onClick={() => {
                onSelect(other.id);
              }}
            >
              {other.label}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function NodeCard({
  node,
  graph,
  withAgent,
  onSelect,
}: {
  node: Node;
  graph: GraphOut;
  withAgent: boolean;
  onSelect: (id: string) => void;
}) {
  const { card } = node;
  return (
    <Card as="section" aria-label="Selected node" className={styles.card}>
      <div className={styles.cardHead}>
        <h2 className={styles.cardTitle}>{node.label}</h2>
        <Badge tone="accent">{node.kind}</Badge>
        {!node.current && <Badge tone="warning">not current</Badge>}
      </div>
      {withAgent && <p className={styles.meta}>Store of {node.agent}</p>}
      {card.text !== "" && <p className={styles.text}>{card.text}</p>}
      <p className={styles.meta}>Source: {card.source}</p>
      <p className={styles.meta}>
        Last confirmed {dayTime(card.last_confirmed)}
      </p>
      {card.valid_to != null && (
        <p className={styles.meta}>Ended {dayTime(card.valid_to)}</p>
      )}
      <Connections node={node} graph={graph} onSelect={onSelect} />
    </Card>
  );
}

function Picture({
  graph,
  selected,
  withAgent,
  onSelect,
}: {
  graph: GraphOut;
  selected: string | null;
  withAgent: boolean;
  onSelect: (id: string) => void;
}) {
  const layout = useMemo(
    () =>
      layoutGraph(
        graph.nodes.map((n) => n.id),
        graph.edges.map((e) => ({ from: e.from, to: e.to })),
      ),
    [graph],
  );
  return (
    <svg
      role="group"
      aria-label="Graph of what is known"
      viewBox={`0 0 ${String(layout.width)} ${String(layout.height)}`}
      className={styles.svg}
    >
      <g aria-hidden="true">
        {graph.edges.map((edge) => {
          const a = layout.at.get(edge.from);
          const b = layout.at.get(edge.to);
          if (!a || !b) return null;
          return (
            <line
              key={`${edge.from}|${edge.type}|${edge.to}`}
              x1={a.x}
              y1={a.y}
              x2={b.x}
              y2={b.y}
              className={styles.edge}
              data-type={edge.type}
            />
          );
        })}
      </g>
      {graph.nodes.map((node) => {
        const at = layout.at.get(node.id);
        return at ? (
          <NodeShape
            key={node.id}
            node={node}
            at={at}
            selected={node.id === selected}
            withAgent={withAgent}
            onSelect={() => {
              onSelect(node.id);
            }}
          />
        ) : null;
      })}
    </svg>
  );
}

/**
 * The Memory tab: what the team knows, as a graph. Entities are circles, records are
 * squares, links are lines; a node's card opens beside it (below it on a phone).
 */
export function MemoryView() {
  const [agent, setAgent] = useState(ALL);
  const [selected, setSelected] = useState<string | null>(null);
  const { graph, unreachable } = useGraph(agent === ALL ? null : agent);
  const chosen = graph?.nodes.find((n) => n.id === selected) ?? null;
  const withAgent = agent === ALL;

  return (
    <div className={styles.view}>
      <h1 className={styles.heading}>Memory</h1>
      {graph !== null && graph.agents.length > 1 && (
        <SegmentedControl
          label="Whose Store"
          options={[
            { value: ALL, label: "Everyone" },
            ...graph.agents.map((name) => ({ value: name, label: name })),
          ]}
          value={agent}
          onChange={(next) => {
            setAgent(next);
            setSelected(null);
          }}
        />
      )}
      {unreachable && (
        <p role="alert" className={styles.problem}>
          Can’t read the Stores. Is the daemon running? <code>ea status</code>
        </p>
      )}
      {graph !== null && graph.nodes.length === 0 && (
        <EmptyState title="Nothing known yet">
          What agents write with <code>ea add</code> and <code>ea write</code>{" "}
          shows up here.
        </EmptyState>
      )}
      {graph !== null && graph.nodes.length > 0 && (
        <div className={styles.body}>
          <div className={styles.picture}>
            <Picture
              graph={graph}
              selected={selected}
              withAgent={withAgent}
              onSelect={setSelected}
            />
          </div>
          {chosen === null ? (
            <p className={styles.hint}>Select a node to see its card.</p>
          ) : (
            <NodeCard
              node={chosen}
              graph={graph}
              withAgent={withAgent}
              onSelect={setSelected}
            />
          )}
        </div>
      )}
    </div>
  );
}
