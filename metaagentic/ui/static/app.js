import React, { useState, useEffect, useRef, useCallback } from "react";
import { createRoot } from "react-dom/client";
import htm from "htm";
import { arrange, NODE_W, NODE_H } from "./layout.js";

const html = htm.bind(React.createElement);

async function api(method, path, body) {
  const r = await fetch("/api" + path, {
    method, headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}

// Kind-specific fields (JSON-typed when `json`), mirroring the step constructors.
const FIELDS = {
  agentic: [["client"], ["system_prompt", "text"], ["prompt", "text"], ["model"], ["effort"],
            ["json_schema", "json"], ["client_options", "json"]],
  script: [["language"], ["script", "text"]],
  human: [["prompt", "text"]],
  natural: [["function", "text"]],
  workflow: [["path"]],
  box: [],
  initial: [], final: [],
};

const DEFAULTS = {
  agentic: (id) => ({ client: "claude", system_prompt: "", prompt: "{output}" }),
  script: () => ({ script: "print('hello')" }),
  natural: () => ({ function: "metaagentic.steps.natural:identity" }),
  human: () => ({ prompt: "" }),
  workflow: () => ({ path: "" }),
  box: () => ({ workflow: { steps: [{ kind: "initial", id: "start", transitions: ["next"] }, { kind: "final", id: "end" }], transitions: { start: { next: "end" } } } }),
};
const defaults = (kind, id) => (DEFAULTS[kind] ? DEFAULTS[kind](id) : {});

function WorkflowList({ names, current, onSelect, onCreate, onDelete }) {
  const [name, setName] = useState("");
  return html`<div class="pane">
    <h2>Workflows</h2>
    <form class="row" onSubmit=${(e) => { e.preventDefault(); if (name.trim()) { onCreate(name.trim()); setName(""); } }}>
      <input placeholder="nouveau workflow" value=${name} onInput=${(e) => setName(e.target.value)} />
      <button>+</button>
    </form>
    <div class="grow">${names.map((n) => html`
      <div key=${n} class=${"wf" + (n === current ? " on" : "")} onClick=${() => onSelect(n)}>
        <span>${n}</span>
        <span class="x" title="supprimer" onClick=${(e) => { e.stopPropagation(); onDelete(n); }}>×</span>
      </div>`)}</div>
  </div>`;
}

function Chat({ state, onUpdate, setError }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef();
  useEffect(() => { end.current?.scrollIntoView(); }, [state?.chat, busy]);
  const send = async (e) => {
    e.preventDefault();
    if (!text.trim() || busy) return;
    const message = text; setText(""); setBusy(true); setError("");
    onUpdate({ ...state, chat: [...state.chat, { role: "user", content: message }] });
    try { onUpdate(await api("POST", `/workflows/${state.name}/chat`, { message })); }
    catch (err) { setError(err.message); }
    setBusy(false);
  };
  return html`<div class="pane">
    <h2>Conversation</h2>
    <div class="msgs">
      ${state?.chat.map((m, i) => html`<div key=${i} class=${"msg " + m.role}>${m.content}</div>`)}
      ${busy && html`<div class="msg assistant pending">…</div>`}
      <div ref=${end}></div>
    </div>
    <form class="row" onSubmit=${send}>
      <textarea rows="3" disabled=${!state} placeholder="Décris le workflow à créer ou modifier (Entrée pour envoyer)"
        value=${text} onInput=${(e) => setText(e.target.value)}
        onKeyDown=${(e) => { if (e.key === "Enter" && !e.shiftKey) send(e); }} />
      <button class="primary" disabled=${!state || busy}>Envoyer</button>
    </form>
  </div>`;
}

function Graph({ state, positions, setPositions, savePositions, path, setPath, selected, setSelected, edgeSel, setEdgeSel, run, setError }) {
  const [mode, setMode] = useState("graph");
  const [kind, setKind] = useState("agentic");
  const [meta, setMeta] = useState({ steps: [] });
  const drag = useRef(null);
  const [link, setLink] = useState(null);
  const [view, setViewBox] = useState({ x: 0, y: 0, w: 900, h: 900 });
  const pan = useRef(null);
  const svg = useRef();
  useEffect(() => { api("GET", "/meta").then(setMeta).catch(() => {}); }, []);
  const wf = state.workflow;
  const pos = (id) => positions[id] || { x: 40, y: 40 };

  const persist = savePositions;
  const fit = (p = positions) => {
    const pts = wf.steps.map((s) => p[s.id]).filter(Boolean); if (!pts.length) return;
    const x0 = Math.min(...pts.map((q) => q.x)) - 40, y0 = Math.min(...pts.map((q) => q.y)) - 40;
    const w = Math.max(...pts.map((q) => q.x)) + NODE_W + 100 - x0, h = Math.max(...pts.map((q) => q.y)) + NODE_H + 60 - y0;
    const r = svg.current.getBoundingClientRect(), k = Math.max(w / r.width, h / r.height, 0.2);
    setViewBox({ x: x0 - (r.width * k - w) / 2, y: y0, w: r.width * k, h: r.height * k });
  };
  const doArrange = () => { const p = arrange(wf); setPositions(p); persist(p); fit(p); };
  const zoom = (f, cx, cy) => setViewBox((v) => ({ x: cx - (cx - v.x) * f, y: cy - (cy - v.y) * f, w: v.w * f, h: v.h * f }));
  useEffect(() => {
    const el = svg.current; if (!el) return;
    const wheel = (e) => { e.preventDefault(); const p = toPoint(e); zoom(e.deltaY < 0 ? 0.87 : 1.15, p.x, p.y); };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, [mode]);
  useEffect(() => { if (svg.current) fit(); }, [state.name, mode]);
  useEffect(() => {
    const key = (e) => {
      if (!["Delete", "Backspace"].includes(e.key) || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
      if (edgeSel) { e.preventDefault(); run({ op: "remove_transition", step: edgeSel.src, label: edgeSel.label }).then(() => setEdgeSel(null)); }
      else if (selected) { e.preventDefault(); run({ op: "remove_step", step: selected }).then(() => setSelected(null)); }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });
  const toPoint = (e) => { const pt = svg.current.createSVGPoint(); pt.x = e.clientX; pt.y = e.clientY;
    return pt.matrixTransform(svg.current.getScreenCTM().inverse()); };
  const onMove = (e) => {
    if (pan.current) { const k = 1 / svg.current.getScreenCTM().a, p = pan.current;
      setViewBox({ ...p.view, x: p.view.x - (e.clientX - p.x) * k, y: p.view.y - (e.clientY - p.y) * k }); return; }
    if (link) setLink({ ...link, to: toPoint(e) });
    if (!drag.current) return; const p = toPoint(e);
    setPositions((ps) => ({ ...ps, [drag.current.id]: { x: p.x - drag.current.dx, y: p.y - drag.current.dy } })); };
  const connect = (dst) => {
    const src = link.src; setLink(null);
    const used = wf.transitions[src] || {}; let label = "next", n = 2;
    while (label in used) label = `t${n++}`;
    run({ op: "add_transition", step: src, label, target: dst }).then(() => { setSelected(null); setEdgeSel({ src, label }); });
  };
  const onUp = () => { pan.current = null; if (link) setLink(null); if (drag.current) { drag.current = null; setPositions((ps) => { persist(ps); return ps; }); } };

  const addStep = () => {
    const ids = new Set(wf.steps.map((s) => s.id));
    let i = 1; while (ids.has(`${kind}${i}`)) i++;
    const id = `${kind}${i}`;
    const final = wf.steps.find((s) => s.kind === "final");
    const step = { kind, id, ...defaults(kind, id) };
    const wiring = kind === "final" ? {} : { next: final ? final.id : wf.steps[0].id };
    setPositions((ps) => ({ ...ps, [id]: { x: 60 + 30 * (i % 5), y: 60 + 30 * (i % 5) } }));
    run({ op: "add_step", step, wiring }).then(() => setSelected(id));
  };

  const edges = [];
  for (const [src, labels] of Object.entries(wf.transitions))
    for (const [label, dst] of Object.entries(labels)) edges.push({ src, dst, label });

  const edgePath = (e) => {
    const a = pos(e.src), b = pos(e.dst), cx = NODE_W / 2;
    if (e.src === e.dst) return { d: `M${a.x + NODE_W},${a.y + 14} c50,-10 50,34 0,24`, lx: a.x + NODE_W + 34, ly: a.y + NODE_H / 2 };
    if (b.y > a.y + NODE_H / 2) {
      const x1 = a.x + cx, y1 = a.y + NODE_H, x2 = b.x + cx, y2 = b.y, k = Math.max(30, (y2 - y1) / 2);
      return { d: `M${x1},${y1} C${x1},${y1 + k} ${x2},${y2 - k} ${x2},${y2}`, lx: (x1 + x2) / 2 + 4, ly: (y1 + y2) / 2 };
    }
    const x1 = a.x + NODE_W, y1 = a.y + NODE_H / 2, x2 = b.x + NODE_W, y2 = b.y + NODE_H / 2, o = 60 + Math.abs(x1 - x2) / 4;
    return { d: `M${x1},${y1} C${x1 + o},${y1} ${x2 + o},${y2} ${x2},${y2}`, lx: Math.max(x1, x2) + o * 0.75 + 6, ly: (y1 + y2) / 2 };
  };

  return html`<div class="graph">
    <div class="row crumbs">
      <a onClick=${() => setPath([])}>${state.name}</a>
      ${path.map((id, i) => html`<span key=${id}> › <a onClick=${() => setPath(path.slice(0, i + 1))}>${id}</a></span>`)}
    </div>
    <div class="row">
      <select style=${{ width: 110 }} value=${kind} onChange=${(e) => setKind(e.target.value)}>
        ${meta.steps.map((k) => html`<option key=${k}>${k}</option>`)}</select>
      <button onClick=${addStep}>+ Étape</button>
      <button disabled=${!selected} onClick=${() => run({ op: "remove_step", step: selected }).then(() => setSelected(null))}>Supprimer</button>
      <button class="primary" onClick=${doArrange}>Arrange</button>
      <button title="Ajuster" onClick=${() => fit()}>⤢</button><button onClick=${() => { const v = view; zoom(0.8, v.x + v.w / 2, v.y + v.h / 2); }}>+</button><button onClick=${() => { const v = view; zoom(1.25, v.x + v.w / 2, v.y + v.h / 2); }}>−</button>
      <span class="grow"></span>
      <button onClick=${() => setMode(mode === "graph" ? "scxml" : "graph")}>${mode === "graph" ? "SCXML" : "Graphe"}</button>
    </div>
    ${mode === "scxml" ? html`<pre>${state.scxml}</pre>` : html`
    <svg ref=${svg} viewBox=${`${view.x} ${view.y} ${view.w} ${view.h}`} preserveAspectRatio="xMinYMin meet" onMouseMove=${onMove} onMouseUp=${onUp} onMouseLeave=${onUp}
         onMouseDown=${(e) => { if (e.target === svg.current) { setSelected(null); setEdgeSel(null); pan.current = { x: e.clientX, y: e.clientY, view }; } }}>
      <defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
        <path d="M0,0 L10,5 L0,10 z" fill="#5b6574" /></marker></defs>
      ${edges.map((e) => { const p = edgePath(e); const on = edgeSel && edgeSel.src === e.src && edgeSel.label === e.label;
        const pick = (ev) => { ev.stopPropagation(); setSelected(null); setEdgeSel({ src: e.src, label: e.label }); };
        return html`<g key=${e.src + e.label}>
        <path class=${"edge" + (on ? " sel" : "")} d=${p.d} marker-end="url(#arrow)" />
        <path class="hit" d=${p.d} onMouseDown=${pick} />
        <text class=${"edge-label" + (on ? " sel" : "")} x=${p.lx} y=${p.ly} text-anchor="middle" onMouseDown=${pick}>${e.label}</text></g>`; })}
      ${link && html`<line class="ghost" x1=${pos(link.src).x + NODE_W / 2} y1=${pos(link.src).y + NODE_H} x2=${link.to.x} y2=${link.to.y} />`}
      ${wf.steps.map((s) => { const p = pos(s.id); return html`
        <g key=${s.id} class=${`node ${s.kind} ${selected === s.id ? "sel" : ""}`} transform=${`translate(${p.x},${p.y})`}
           onMouseDown=${(ev) => { const pt = toPoint(ev); drag.current = { id: s.id, dx: pt.x - p.x, dy: pt.y - p.y }; setSelected(s.id); setEdgeSel(null); ev.stopPropagation(); }}
           onMouseUp=${() => { if (link && s.kind !== "initial") connect(s.id); }}
           onDoubleClick=${() => { if (s.kind === "box") setPath([...path, s.id]); }}>
          <rect class="box" width=${NODE_W} height=${NODE_H} />
          ${s.kind === "initial" ? html`<circle class="marker" cx=${NODE_W / 2} cy=${NODE_H - 18} r="18" />
            <text x=${NODE_W / 2 + 28} y=${NODE_H - 12}>${s.id}</text>`
          : s.kind === "final" ? html`<circle class="marker-out" cx=${NODE_W / 2} cy="20" r="19" /><circle class="marker" cx=${NODE_W / 2} cy="20" r="11" />
            <text x=${NODE_W / 2 + 30} y="26">${s.id}</text>`
          : html`<text class="k" x=${NODE_W / 2} y="22" text-anchor="middle">${s.kind === "box" ? `box · ${s.workflow.steps.length} étapes ⤵` : s.kind}</text>
            <text x=${NODE_W / 2} y="45" text-anchor="middle">${s.id}</text>`}
          ${s.kind !== "final" && html`<circle class="handle" cx=${NODE_W / 2} cy=${NODE_H} r="7" title="glisser vers une étape pour créer une transition"
            onMouseDown=${(ev) => { ev.stopPropagation(); setSelected(s.id); setEdgeSel(null); setLink({ src: s.id, to: toPoint(ev) }); }} />`}
          </g>`; })}
    </svg>`}
  </div>`;
}

function Field({ label, value, kind, onCommit }) {
  const asText = kind === "json" ? JSON.stringify(value ?? null, null, 2) : value ?? "";
  const [v, setV] = useState(asText);
  useEffect(() => setV(asText), [asText]);
  const commit = () => {
    if (v === asText) return;
    if (kind === "json") { try { onCommit(JSON.parse(v)); } catch { onCommit(undefined, "JSON invalide"); } }
    else onCommit(v);
  };
  return html`<div><label>${label}</label>
    ${kind ? html`<textarea rows=${kind === "json" ? 4 : 5} value=${v} onInput=${(e) => setV(e.target.value)} onBlur=${commit}
        onKeyDown=${(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); commit(); } }} />`
      : html`<input value=${v} onInput=${(e) => setV(e.target.value)} onBlur=${commit}
        onKeyDown=${(e) => { if (e.key === "Enter") { e.preventDefault(); commit(); } else if (e.key === "Escape") setV(asText); }} />`}</div>`;
}

function EdgeSettings({ wf, edge, run, setEdgeSel }) {
  const target = wf.transitions[edge.src]?.[edge.label];
  if (target === undefined) return null;
  const rename = (label) => { label = label.trim(); if (!label || label === edge.label) return;
    run({ ops: [{ op: "add_transition", step: edge.src, label, target }, { op: "remove_transition", step: edge.src, label: edge.label }] })
      .then(() => setEdgeSel({ src: edge.src, label })); };
  return html`<div class="settings"><h3 style=${{ margin: 0 }}>Transition</h3>
    <div><label>de</label><input value=${edge.src} disabled /></div>
    <${Field} label="label" value=${edge.label} onCommit=${rename} />
    <div><label>vers</label><select value=${target}
      onChange=${(e) => run({ op: "retarget_transition", step: edge.src, label: edge.label, target: e.target.value })}>
      ${wf.steps.filter((s) => s.kind !== "initial").map((s) => html`<option key=${s.id}>${s.id}</option>`)}</select></div>
    <button onClick=${() => run({ op: "remove_transition", step: edge.src, label: edge.label }).then(() => setEdgeSel(null))}>Supprimer la transition</button>
  </div>`;
}

function Settings({ state, selected, setSelected, openBox, run, setError, kinds, edgeSel, setEdgeSel }) {
  const wf = state.workflow;
  if (edgeSel) return html`<${EdgeSettings} wf=${wf} edge=${edgeSel} run=${run} setEdgeSel=${setEdgeSel} />`;
  const step = wf.steps.find((s) => s.id === selected);
  const [newLabel, setNewLabel] = useState("");
  if (!step) return html`<div class="settings"><h3 style=${{ margin: 0 }}>Workflow</h3>
    <${Field} label="name" value=${wf.name} onCommit=${(v) => run({ op: "set_properties", name: v })} />
    <${Field} label="max_steps" value=${String(wf.max_steps)} onCommit=${(v) => run({ op: "set_properties", max_steps: v })} />
    <div style=${{ color: "var(--dim)" }}>Sélectionne une étape pour éditer ses paramètres.</div></div>`;
  const wiring = wf.transitions[step.id] || {};
  const ids = wf.steps.map((s) => s.id);
  return html`<div class="settings">
    <${Field} key=${"id" + step.id} label="id" value=${step.id}
      onCommit=${(v) => { v = v.trim(); if (v) run({ op: "rename_step", step: step.id, new_id: v }).then(() => setSelected(v)); }} />
    ${step.kind === "box" && html`<button class="primary" onClick=${() => openBox(step.id)}>Ouvrir la box (double-clic)</button>`}
    <div><label>kind</label><select value=${step.kind}
      onChange=${(e) => run({ op: "change_step_kind", step: step.id, kind: e.target.value, fields: defaults(e.target.value, step.id) })}>
      ${kinds.map((k) => html`<option key=${k}>${k}</option>`)}</select></div>
    ${(FIELDS[step.kind] || []).map(([f, t]) => html`<${Field} key=${step.id + f} label=${f} kind=${t} value=${step[f]}
      onCommit=${(v, err) => err ? setError(err) : run({ op: "update_step", step: step.id, fields: { [f]: v } })} />`)}
    ${step.kind !== "final" && html`<div><label>transitions</label>
      ${Object.entries(wiring).map(([label, target]) => html`<div class="trrow" key=${label}>
        <${Field} key=${label} label="" value=${label} onCommit=${(v) => { v = v.trim(); if (v) run({ ops: [{ op: "add_transition", step: step.id, label: v, target }, { op: "remove_transition", step: step.id, label }] }); }} /><select value=${target}
          onChange=${(e) => run({ op: "retarget_transition", step: step.id, label, target: e.target.value })}>
          ${ids.filter((i) => i !== wf.steps.find((s) => s.kind === "initial")?.id).map((i) => html`<option key=${i}>${i}</option>`)}</select>
        <button onClick=${() => run({ op: "remove_transition", step: step.id, label })}>×</button></div>`)}
      <form class="trrow" onSubmit=${(e) => { e.preventDefault(); const t = ids.find((i) => i !== step.id && wf.steps.find((s) => s.id === i).kind !== "initial") || step.id;
        if (newLabel.trim()) run({ op: "add_transition", step: step.id, label: newLabel.trim(), target: t }).then(() => setNewLabel("")); }}>
        <input placeholder="nouveau label" value=${newLabel} onInput=${(e) => setNewLabel(e.target.value)} />
        <span></span><button>+</button></form></div>`}
  </div>`;
}

function App() {
  const [names, setNames] = useState([]);
  const [state, setState] = useState(null);
  const [positions, setPositions] = useState({});
  const [selected, setSelected] = useState(null);
  const [edgeSel, setEdgeSel] = useState(null);
  const [error, setError] = useState("");
  const [kinds, setKinds] = useState([]);
  const [path, setPathRaw] = useState([]);
  const posRef = useRef({});
  posRef.current = positions;
  const setPath = (p) => { setPathRaw(p); setSelected(null); setEdgeSel(null); };
  const prefix = path.map((p) => p + "/").join("");
  let sub = state?.workflow, valid = !!state;
  for (const id of path) { const st = sub?.steps.find((s) => s.id === id); if (st?.kind === "box") sub = st.workflow; else { valid = false; break; } }
  useEffect(() => { if (state && !valid) setPathRaw([]); }, [state, valid]);
  const view = valid ? sub : state?.workflow;
  const local = {};
  for (const [k, v] of Object.entries(positions)) if (prefix === "" ? !k.includes("/") : k.startsWith(prefix)) local[k.slice(prefix.length)] = v;
  const merge = (full, loc) => { const out = {}; for (const [k, v] of Object.entries(full)) if (!(prefix === "" ? !k.includes("/") : k.startsWith(prefix))) out[k] = v;
    for (const [k, v] of Object.entries(loc)) out[prefix + k] = v; return out; };
  const setLocal = (u) => setPositions((full) => { const cur = {}; for (const [k, v] of Object.entries(full)) if (prefix === "" ? !k.includes("/") : k.startsWith(prefix)) cur[k.slice(prefix.length)] = v;
    return merge(full, typeof u === "function" ? u(cur) : u); });
  const savePositions = (loc) => api("PUT", `/workflows/${state.name}/positions`, { positions: merge(posRef.current, loc) }).catch(() => {});
  useEffect(() => { // nested levels have no layout yet
    if (!valid || !view || path.length === 0) return;
    if (view.steps.some((s) => !(s.id in local))) setLocal((cur) => ({ ...arrange(view), ...cur }));
  });

  const apply = useCallback((s) => {
    setState(s);
    setPositions((old) => {
      const missing = s.workflow.steps.some((st) => !(st.id in s.positions) && !(st.id in old));
      if (Object.keys(s.positions).length === 0 && missing && Object.keys(old).length === 0) return arrange(s.workflow);
      const merged = { ...s.positions, ...old };
      return missing ? { ...arrange(s.workflow), ...merged } : merged;
    });
  }, []);
  const refresh = () => api("GET", "/workflows").then((r) => setNames(r.workflows));
  useEffect(() => { refresh(); api("GET", "/meta").then((m) => setKinds(m.steps)); }, []);

  const select = async (n) => {
    setPathRaw([]); setError(""); setSelected(null); setEdgeSel(null); setPositions({});
    try { apply(await api("GET", `/workflows/${n}`)); } catch (e) { setError(e.message); }
  };
  const create = async (name) => { try { setPositions({}); apply(await api("POST", "/workflows", { name })); refresh(); } catch (e) { setError(e.message); } };
  const del = async (n) => { if (!confirm(`Supprimer ${n} ?`)) return;
    await api("DELETE", `/workflows/${n}`); if (state?.name === n) setState(null); refresh(); };
  const run = async (op) => { setError(""); try { const s = await api("POST", `/workflows/${state.name}/ops`, { ...op, path }); apply(s); refresh(); }
    catch (e) { setError(e.message); throw e; } };
  const onChat = (s) => { apply(s); refresh(); };

  return html`<div class="app">
    <${WorkflowList} names=${names} current=${state?.name} onSelect=${select} onCreate=${create} onDelete=${del} />
    <div class="pane" style=${{ minHeight: 0 }}>
      <${Chat} state=${state} onUpdate=${onChat} setError=${setError} />
      ${error && html`<div class="err">${error}</div>`}
    </div>
    <div class="pane right">
      ${state ? html`
        <${Graph} state=${{ ...state, workflow: view }} positions=${local} setPositions=${setLocal} savePositions=${savePositions} path=${path} setPath=${setPath} selected=${selected}
          setSelected=${setSelected} edgeSel=${edgeSel} setEdgeSel=${setEdgeSel} run=${(op) => run(op).catch(() => {})} setError=${setError} />
        <${Settings} state=${{ ...state, workflow: view }} openBox=${(id) => setPath([...path, id])} selected=${selected} setSelected=${setSelected} run=${(op) => run(op).catch(() => {})} setError=${setError} kinds=${kinds} edgeSel=${edgeSel} setEdgeSel=${setEdgeSel} />`
      : html`<div class="settings">Choisis ou crée un workflow.</div>`}
    </div>
  </div>`;
}

createRoot(document.getElementById("root")).render(html`<${App} />`);
