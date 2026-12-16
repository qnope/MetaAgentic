// Layered top-to-bottom layout ("arrange"): back edges (cycles) are ignored for layering,
// layers are ordered by barycenter to reduce crossings.
export const NODE_W = 170, NODE_H = 64;
// Agentic steps get an extra line under their id: model and effort (see `agentLine` in app.js).
export const AGENTIC_H = 82;
const GAP_X = 50, GAP_Y = 70, MARGIN = 40;
export const PAD = 28, HEADER = 34;

// Whether a step holds an inline workflow drawn inside it: a box, or a parallel_for_each
// whose sub-workflow is inline.
export const hasInner = (step) => !!step && typeof step.workflow === "object" && step.workflow !== null;

// Size of a step: boxes grow to contain their children (positions are relative to the box's content area).
export function stepSize(step, prefix, positions) {
  if (step.kind === "agentic") return { w: NODE_W, h: AGENTIC_H };
  if (!hasInner(step)) return { w: NODE_W, h: NODE_H };
  const pfx = prefix + step.id + "/";
  let w = 0, h = 0;
  for (const c of step.workflow.steps) {
    const p = positions[pfx + c.id] || { x: 0, y: 0 }, z = stepSize(c, pfx, positions);
    w = Math.max(w, p.x + z.w); h = Math.max(h, p.y + z.h);
  }
  return { w: Math.max(NODE_W, w + 2 * PAD), h: Math.max(NODE_H, h + HEADER + PAD) };
}

// Positions for a whole workflow tree (keys "box/child"), inner levels first so boxes can be sized.
export function arrangeAll(wf, prefix = "", margin = MARGIN) {
  const pos = {};
  for (const s of wf.steps)
    if (hasInner(s)) Object.assign(pos, arrangeAll(s.workflow, prefix + s.id + "/", 0));
  const local = arrange(wf, (s) => stepSize(s, prefix, pos), margin);
  for (const [k, v] of Object.entries(local)) pos[prefix + k] = v;
  return pos;
}

// Fills in the positions missing from `positions` at every level (keeps existing ones).
export function fillMissing(wf, positions) {
  return { ...arrangeAll(wf), ...positions };
}

function arrange(wf, sizeOf, margin) {
  const ids = wf.steps.map((s) => s.id);
  const out = Object.fromEntries(ids.map((i) => [i, []]));
  for (const [src, labels] of Object.entries(wf.transitions))
    for (const dst of Object.values(labels)) if (out[src] && out[dst]) out[src].push(dst);

  // DFS from the initial step (then from leftovers) to find back edges.
  const state = {}, back = new Set();
  const dfs = (u) => {
    state[u] = 1;
    for (const v of out[u]) {
      if (state[v] === 1) back.add(u + ">" + v);
      else if (!state[v]) dfs(v);
    }
    state[u] = 2;
  };
  const initial = wf.steps.find((s) => s.kind === "initial")?.id;
  if (initial) dfs(initial);
  ids.forEach((i) => { if (!state[i]) dfs(i); });

  const fwd = Object.fromEntries(ids.map((i) => [i, out[i].filter((v) => !back.has(i + ">" + v) && v !== i)]));
  const layer = Object.fromEntries(ids.map((i) => [i, 0]));
  const indeg = Object.fromEntries(ids.map((i) => [i, 0]));
  ids.forEach((i) => fwd[i].forEach((v) => indeg[v]++));
  const queue = ids.filter((i) => indeg[i] === 0);
  while (queue.length) {
    const u = queue.shift();
    for (const v of fwd[u]) {
      layer[v] = Math.max(layer[v], layer[u] + 1);
      if (--indeg[v] === 0) queue.push(v);
    }
  }
  const depth = Math.max(0, ...Object.values(layer));
  const layers = Array.from({ length: depth + 1 }, () => []);
  ids.forEach((i) => layers[layer[i]].push(i));

  // Long edges get one dummy node per skipped layer: it reserves a free lane so the edge
  // does not have to cross the steps (or boxes) of the layers in between.
  const preds = Object.fromEntries(ids.map((i) => [i, []]));
  const dummies = new Set();
  ids.forEach((u) => fwd[u].forEach((v) => {
    let prev = u;
    for (let l = layer[u] + 1; l < layer[v]; l++) {
      const d = `~${u}>${v}~${l}`;
      dummies.add(d); preds[d] = [prev]; layers[l].push(d); prev = d;
    }
    preds[v].push(prev);
  }));
  const rank = {};
  layers.forEach((l) => l.forEach((i, k) => (rank[i] = k)));
  for (let pass = 0; pass < 4; pass++) {
    for (let d = 1; d < layers.length; d++) {
      const bary = (i) => preds[i].length ? preds[i].reduce((a, p) => a + rank[p], 0) / preds[i].length : rank[i];
      layers[d].sort((a, b) => bary(a) - bary(b));
      layers[d].forEach((i, k) => (rank[i] = k));
    }
  }
  const size = Object.fromEntries(wf.steps.map((s) => [s.id, sizeOf(s)]));
  dummies.forEach((d) => (size[d] = { w: 40, h: 0 }));
  const rowWidth = (l) => l.reduce((a, i) => a + size[i].w, 0) + Math.max(0, l.length - 1) * GAP_X;
  const rowW = Math.max(...layers.map(rowWidth));
  const pos = {};
  let y = margin;
  layers.forEach((l) => {
    let x = margin + (rowW - rowWidth(l)) / 2;
    l.forEach((i) => { if (!dummies.has(i)) pos[i] = { x, y }; x += size[i].w + GAP_X; });
    y += Math.max(NODE_H, ...l.map((i) => size[i].h)) + GAP_Y;
  });
  return pos;
}
