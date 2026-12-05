import {
  forceCollide,
  forceLink,
  forceManyBody,
  forceSimulation,
  forceX,
  forceY,
  type SimulationLinkDatum,
  type SimulationNodeDatum,
} from "d3-force";

export interface Point {
  x: number;
  y: number;
}

export interface Layout {
  width: number;
  height: number;
  /** Where each node sits, by node id. */
  at: ReadonlyMap<string, Point>;
}

const MARGIN = 28;
const TICKS = 300;

interface Body extends SimulationNodeDatum {
  id: string;
}

/**
 * Places nodes with a force simulation run to rest, so the same graph always lays out
 * the same way and a screen reader's order never moves under the picture.
 */
export function layoutGraph(
  ids: readonly string[],
  edges: readonly { from: string; to: string }[],
): Layout {
  const side = Math.max(480, Math.ceil(Math.sqrt(ids.length) * 110));
  const bodies: Body[] = ids.map((id) => ({ id }));
  const known = new Set(ids);
  const links: SimulationLinkDatum<Body>[] = edges
    .filter((e) => known.has(e.from) && known.has(e.to))
    .map((e) => ({ source: e.from, target: e.to }));
  const simulation = forceSimulation(bodies)
    .force(
      "link",
      forceLink<Body, SimulationLinkDatum<Body>>(links)
        .id((body) => body.id)
        .distance(70),
    )
    .force("charge", forceManyBody().strength(-220))
    .force("collide", forceCollide(22))
    .force("x", forceX(side / 2).strength(0.06))
    .force("y", forceY(side / 2).strength(0.06))
    .stop();
  simulation.tick(TICKS);
  const clamp = (n: number | undefined) =>
    Math.min(side - MARGIN, Math.max(MARGIN, n ?? side / 2));
  return {
    width: side,
    height: side,
    at: new Map(bodies.map((b) => [b.id, { x: clamp(b.x), y: clamp(b.y) }])),
  };
}
