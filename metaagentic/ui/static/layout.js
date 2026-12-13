// Layered top-to-bottom layout ("arrange"): back edges (cycles) are ignored for layering,
// layers are ordered by barycenter to reduce crossings.
export const NODE_W = 170, NODE_H = 64;
const GAP_X = 50, GAP_Y = 70, MARGIN = 40;

export function arrange(wf) {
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

  const preds = Object.fromEntries(ids.map((i) => [i, []]));
  ids.forEach((i) => fwd[i].forEach((v) => preds[v].push(i)));
  const rank = {};
  layers.forEach((l) => l.forEach((i, k) => (rank[i] = k)));
  for (let pass = 0; pass < 4; pass++) {
    for (let d = 1; d < layers.length; d++) {
      const bary = (i) => preds[i].length ? preds[i].reduce((a, p) => a + rank[p], 0) / preds[i].length : rank[i];
      layers[d].sort((a, b) => bary(a) - bary(b));
      layers[d].forEach((i, k) => (rank[i] = k));
    }
  }
  const tallest = Math.max(...layers.map((l) => l.length));
  const rowW = tallest * (NODE_W + GAP_X) - GAP_X;
  const pos = {};
  layers.forEach((l, d) => {
    const w = l.length * (NODE_W + GAP_X) - GAP_X;
    l.forEach((i, k) => {
      pos[i] = { x: MARGIN + (rowW - w) / 2 + k * (NODE_W + GAP_X), y: MARGIN + d * (NODE_H + GAP_Y) };
    });
  });
  return pos;
}
