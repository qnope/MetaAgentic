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

interface Point {
  x: number;
  y: number;
}

interface PlacedNode {
  node: DependencyNode;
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

/** One box per workspace, side by side, in the order of the nodes; its workflows stacked inside. */
function layout(nodes: DependencyNode[]): Box[] {
  const boxes: Box[] = [];
  for (const node of nodes) {
    let box = boxes.find((b) => b.id === node.workspace_id);
    if (!box) {
      box = { id: node.workspace_id, name: node.workspace_name, x: MARGIN + boxes.length * (BOX_W + BOX_GAP), y: MARGIN, height: 0, nodes: [] };
      boxes.push(box);
    }
    box.nodes.push({ node, x: box.x + PAD, y: box.y + HEADER + box.nodes.length * (NH + ROW_GAP) });
  }
  for (const box of boxes) box.height = HEADER + box.nodes.length * (NH + ROW_GAP) - ROW_GAP + PAD;
  return boxes;
}

const centerOf = (n: PlacedNode): Point => ({ x: n.x + NW / 2, y: n.y + NH / 2 });

/** The point where the segment from the center of `n` toward `toward` leaves the rect of `n`. */
function borderPoint(n: PlacedNode, toward: Point): Point {
  const c = centerOf(n);
  const dx = toward.x - c.x;
  const dy = toward.y - c.y;
  const scale = 1 / Math.max(Math.abs(dx) / (NW / 2), Math.abs(dy) / (NH / 2), 1e-9);
  return { x: c.x + dx * scale, y: c.y + dy * scale };
}

/** The path of an arrow and the place of its label: a line between two boxes, a curve inside one box. */
function arrow(from: PlacedNode, to: PlacedNode): { d: string; label: Point } {
  if (from.x !== to.x) {
    const start = borderPoint(from, centerOf(to));
    const end = borderPoint(to, centerOf(from));
    return { d: `M${start.x},${start.y} L${end.x},${end.y}`, label: { x: (start.x + end.x) / 2, y: (start.y + end.y) / 2 } };
  }
  const start = { x: from.x + NW, y: centerOf(from).y };
  const end = { x: to.x + NW, y: centerOf(to).y };
  const reach = start.x + BULGE;
  return {
    d: `M${start.x},${start.y} C${reach},${start.y} ${reach},${end.y} ${end.x},${end.y}`,
    // The middle of the cubic curve.
    label: { x: start.x + (BULGE * 3) / 4, y: (start.y + end.y) / 2 },
  };
}

/** Every workflow as a node in a box per workspace, and an arrow per sub-workflow reference. */
export default function DependencyGraph({ graph, open, onOpen }: Props) {
  if (graph.nodes.length === 0) {
    return (
      <div className="graph">
        <div className="empty-g">No workflow yet.</div>
      </div>
    );
  }
  const boxes = layout(graph.nodes);
  const placed = new Map(boxes.flatMap((b) => b.nodes).map((p) => [nodeKey(p.node), p]));
  const openKey = open ? keyOf(open) : null;
  const right = boxes[boxes.length - 1].x + BOX_W + BULGE + MARGIN;
  const bottom = Math.max(...boxes.map((b) => b.y + b.height)) + MARGIN;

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
          const from = placed.get(keyOf(edge.from));
          const to = placed.get(keyOf(edge.to));
          if (!from || !to) return null;
          const { d, label } = arrow(from, to);
          return (
            <g key={i} className="edge">
              <path className="line" d={d} markerEnd="url(#dep-arr)" />
              <text x={label.x} y={label.y + 4} textAnchor="middle">
                {edge.state}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
