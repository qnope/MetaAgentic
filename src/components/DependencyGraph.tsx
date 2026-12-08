import { labelSize } from '../graphLayout';
import type { WorkflowRef } from '../types';

/** A workflow of the result of the `dependency_graph` tool. */
export interface DependencyNode {
  id: string;
  name: string;
  workspace_id: string;
  workspace_name: string;
}

/** A sub-workflow state of `from` that references `to`. */
export interface DependencyEdge {
  from: WorkflowRef;
  to: WorkflowRef;
  /** The name of the sub-workflow state. */
  state: string;
}

/** The result of the `dependency_graph` tool. */
export interface DependencyGraphResult {
  nodes: DependencyNode[];
  edges: DependencyEdge[];
}

interface Props {
  graph: DependencyGraphResult;
  /** The open workflow, highlighted. */
  open: WorkflowRef | null;
  onOpen: (workspace: string, workflow: string) => void;
}

const NW = 180;
const NH = 44;
const PAD = 16;
const HEADER = 34;
const ROW_GAP = 18;
const BOX_GAP = 120;
const MARGIN = 24;
const BOX_W = NW + 2 * PAD;
/** How far a curve between two nodes of the same box bulges to the right. */
const BULGE = 70;
/** The space between two lanes above the boxes, where the arrows between boxes that are not side by side run. */
const LANE = 26;
/** How far from a box the vertical part of an arrow that runs on a lane is, and the step between two of them. */
const CHANNEL = 20;
const CHANNEL_STEP = 8;
/** The number of vertical parts side by side in one gap between two boxes, before they share one. */
const CHANNELS = 6;

interface Point {
  x: number;
  y: number;
}

interface PlacedNode {
  node: DependencyNode;
  /** The index of its box, from the left. */
  column: number;
  /** The top-left corner. */
  x: number;
  y: number;
}

interface Box {
  id: string;
  name: string;
  x: number;
  y: number;
  height: number;
  nodes: PlacedNode[];
}

const keyOf = (ref: WorkflowRef) => `${ref.workspace}/${ref.workflow}`;
const nodeKey = (node: DependencyNode) => keyOf({ workspace: node.workspace_id, workflow: node.id });

/** One box per workspace, side by side, in the order of the nodes, under `top`; its workflows stacked inside. */
function layout(nodes: DependencyNode[], top: number): Box[] {
  const boxes: Box[] = [];
  for (const node of nodes) {
    let box = boxes.find((b) => b.id === node.workspace_id);
    if (!box) {
      box = { id: node.workspace_id, name: node.workspace_name, x: MARGIN + boxes.length * (BOX_W + BOX_GAP), y: top, height: 0, nodes: [] };
      boxes.push(box);
    }
    box.nodes.push({ node, column: boxes.indexOf(box), x: box.x + PAD, y: box.y + HEADER + box.nodes.length * (NH + ROW_GAP) });
  }
  for (const box of boxes) box.height = HEADER + box.nodes.length * (NH + ROW_GAP) - ROW_GAP + PAD;
  return boxes;
}

const centerOf = (n: PlacedNode): Point => ({ x: n.x + NW / 2, y: n.y + NH / 2 });

interface Route {
  d: string;
  label: Point;
}

const polyline = (points: Point[]) => points.map((p, i) => `${i ? 'L' : 'M'}${p.x},${p.y}`).join(' ');

/** A curve out of the right side of `from` into the right side of `to`, two nodes of the same box. */
function sameBox(from: PlacedNode, to: PlacedNode): Route {
  const start = { x: from.x + NW, y: centerOf(from).y };
  const end = { x: to.x + NW, y: centerOf(to).y };
  const reach = start.x + BULGE;
  return {
    d: `M${start.x},${start.y} C${reach},${start.y} ${reach},${end.y} ${end.x},${end.y}`,
    // The middle of the cubic curve.
    label: { x: start.x + (BULGE * 3) / 4, y: (start.y + end.y) / 2 },
  };
}

/** The sides of `from` and `to` that face each other: x of the side of `from`, then x of the side of `to`. */
function facingSides(from: PlacedNode, to: PlacedNode): [number, number] {
  return to.column > from.column ? [from.x + NW, to.x] : [from.x, to.x + NW];
}

/** A line between the facing sides of two nodes of boxes side by side: it only crosses the gap between them. */
function sideBySide(from: PlacedNode, to: PlacedNode): Route {
  const [startX, endX] = facingSides(from, to);
  const start = { x: startX, y: centerOf(from).y };
  const end = { x: endX, y: centerOf(to).y };
  return { d: polyline([start, end]), label: { x: (start.x + end.x) / 2, y: (start.y + end.y) / 2 } };
}

/**
 * A route between two nodes of boxes that are not side by side, around the boxes in between: out of the side
 * of `from`, up the gap next to its box to the lane `lane` above every box, along it to the gap next to the box
 * of `to`, then down and into the side of `to`. The label lies on the lane.
 */
function overTheBoxes(from: PlacedNode, to: PlacedNode, lane: number, laneY: number): Route {
  const [startX, endX] = facingSides(from, to);
  const direction = Math.sign(endX - startX);
  const channel = CHANNEL + (lane % CHANNELS) * CHANNEL_STEP;
  // The node sides are PAD inside their boxes.
  const outX = startX + direction * (PAD + channel);
  const inX = endX - direction * (PAD + channel);
  const fromY = centerOf(from).y;
  const toY = centerOf(to).y;
  return {
    d: polyline([
      { x: startX, y: fromY },
      { x: outX, y: fromY },
      { x: outX, y: laneY },
      { x: inX, y: laneY },
      { x: inX, y: toY },
      { x: endX, y: toY },
    ]),
    label: { x: (outX + inX) / 2, y: laneY },
  };
}

const crossesBoxes = (from: PlacedNode, to: PlacedNode) => Math.abs(from.column - to.column) > 1;

/** Every workflow as a node in a box per workspace, and an arrow per sub-workflow reference. */
export default function DependencyGraph({ graph, open, onOpen }: Props) {
  if (graph.nodes.length === 0) {
    return (
      <div className="graph">
        <div className="empty-g">No workflow yet.</div>
      </div>
    );
  }
  const laneY = (lane: number) => MARGIN + lane * LANE;
  // The boxes go under one lane per arrow between boxes that are not side by side.
  const ends = (boxes: Box[]) => {
    const placed = new Map(boxes.flatMap((b) => b.nodes).map((p) => [nodeKey(p.node), p]));
    return graph.edges.map((edge) => [placed.get(keyOf(edge.from)), placed.get(keyOf(edge.to))] as const);
  };
  const lanes = ends(layout(graph.nodes, 0)).filter(([from, to]) => from && to && crossesBoxes(from, to)).length;
  const boxes = layout(graph.nodes, laneY(lanes));
  const openKey = open ? keyOf(open) : null;
  const right = boxes[boxes.length - 1].x + BOX_W + BULGE + MARGIN;
  const bottom = Math.max(...boxes.map((b) => b.y + b.height)) + MARGIN;
  let usedLanes = 0;
  const routes = ends(boxes).map(([from, to]) => {
    if (!from || !to) return null;
    if (from.column === to.column) return sameBox(from, to);
    if (!crossesBoxes(from, to)) return sideBySide(from, to);
    const lane = usedLanes++;
    return overTheBoxes(from, to, lane, laneY(lane));
  });

  return (
    <div className="graph">
      <svg width={right} height={bottom}>
        <defs>
          <marker id="dep-arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
            <path d="M0,0L10,5L0,10z" fill="#4a5266" />
          </marker>
        </defs>
        {boxes.map((box) => (
          <g key={box.id} className="ws-box">
            <rect className="ws-body" x={box.x} y={box.y} width={BOX_W} height={box.height} rx="12" fill="#151924" stroke="#2f3647" strokeWidth="1.5" />
            <text className="ws-title" x={box.x + PAD} y={box.y + 22} fill="#8a92a5" fontSize="12" fontWeight="600">
              {box.name}
            </text>
            {box.nodes.map((p) => (
              <g
                key={p.node.id}
                className={`node${nodeKey(p.node) === openKey ? ' sel' : ''}`}
                transform={`translate(${p.x},${p.y})`}
                style={{ cursor: 'pointer' }}
                onClick={() => onOpen(p.node.workspace_id, p.node.id)}
              >
                <rect className="body" width={NW} height={NH} rx="10" />
                <text className="name" x="14" y={NH / 2 + 5}>
                  {p.node.name}
                </text>
              </g>
            ))}
          </g>
        ))}
        {graph.edges.map((edge, i) => {
          const route = routes[i];
          if (!route) return null;
          const size = labelSize(edge.state);
          return (
            <g key={i} className="edge">
              <path className="line" d={route.d} markerEnd="url(#dep-arr)" />
              {/* On a background that hides the line under it, as the labels of the workflow graph. */}
              <g className="edge-label">
                <rect
                  className="bg"
                  x={route.label.x - size.width / 2}
                  y={route.label.y - size.height / 2}
                  width={size.width}
                  height={size.height}
                  rx={4}
                />
                <text x={route.label.x} y={route.label.y + 4} textAnchor="middle">
                  {edge.state}
                </text>
              </g>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
