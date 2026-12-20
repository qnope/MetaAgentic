import React, { useState, useEffect, useRef, useCallback } from "react";
import { createRoot } from "react-dom/client";
import htm from "htm";
import { marked } from "marked";
import DOMPurify from "dompurify";
import { markedHighlight } from "marked-highlight";
import { arrangeAll, fillMissing, hasInner, stepSize, NODE_H, PAD, HEADER } from "./layout.js";
import { t, referenceInfo, language, LANGUAGES, setLanguage } from "./i18n.js";
import { highlightCode, ScriptEditor } from "./code.js";
import { api } from "./api.js";
import { useSaveOnUnmount } from "./save_on_leave.js";
import { LaunchDialog, QuestionPanel, openRunWindow, runWindowUrl } from "./launch.js";
import { FolderBar, OpenFolderDialog, rememberFolder } from "./folders.js";

const html = htm.bind(React.createElement);


// A workflow name may hold a folder (`examples/interview`): its `/` is encoded in the URL.
const workflowUrl = (name) => `/workflows/${encodeURIComponent(name)}`;

// Kind-specific fields (JSON-typed when `json`), mirroring the step constructors.
const FIELDS = {
  agentic: [["client", "client"], ["system_prompt", "text"], ["prompt", "text"], ["model"], ["effort"],
            ["json_schema", "schema"], ["permissions", "permissions"], ["client_options", "json"]],
  script: [["language", "language"], ["script", "code"]],
  workflow: [["path"]],
  box: [],
  parallel_for_each: [["items"], ["sub-workflow", "subworkflow"], ["max_parallel", "int"], ["worktree", "worktree"]],
  initial: [], final: [],
};

const DEFAULTS = {
  agentic: () => ({ client: "claude", system_prompt: "", prompt: "{{previous}}" }),
  script: () => ({ script: "print('hello')" }),
  // A workflow step needs a non-empty `path` (checked by `WorkflowStep`): start from a
  // placeholder file name, like a parallel_for_each switched to a file.
  workflow: () => ({ path: "sub.json" }),
  box: () => ({ workflow: emptyWorkflow() }),
  parallel_for_each: () => ({ items: "input.items", workflow: emptyWorkflow() }),
};
function emptyWorkflow() {
  return { steps: [{ kind: "initial", id: "start", transitions: ["next"] }, { kind: "final", id: "end" }], transitions: { start: { next: "end" } } };
}
const defaults = (kind) => (DEFAULTS[kind] ? DEFAULTS[kind]() : {});

// What an agentic node shows under its id, to see at a glance which agent does what: its model and
// effort ("défaut" for an unset model: the harness picks), shortened to fit the node (the node's
// tooltip gives them in full).
const AGENT_LINE_MAX = 26;
const agentLine = (s) => {
  const unset = !s.model && !s.effort;
  const full = unset ? t("modèle par défaut") : [s.model || t("défaut"), s.effort].filter(Boolean).join(" · ");
  return { text: full.length > AGENT_LINE_MAX ? full.slice(0, AGENT_LINE_MAX - 1) + "…" : full, unset };
};

// Runs of `execute_workflow.py` (any directory), from the registry of `runs.py`: those in
// progress, then the recently ended ones. Double-clicking one opens its live view in a window.
const RECENT_MS = 24 * 3600 * 1000, RECENT_MAX = 5;
const STATUS_TEXT = { running: t("en cours"), done: t("terminé"), failed: t("en échec"), interrupted: t("interrompu") };
const hhmm = (iso) => iso ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";

function useRuns() {
  const [runs, setRuns] = useState([]);
  useEffect(() => {
    let stop = false;
    const poll = () => api("GET", "/runs").then((r) => !stop && setRuns(r.runs)).catch(() => {});
    poll(); const t = setInterval(poll, 2000);
    return () => { stop = true; clearInterval(t); };
  }, []);
  return [runs, setRuns];
}

function RunList() {
  const [runs, setRuns] = useRuns();
  const running = runs.filter((r) => r.status === "running");
  const recent = runs.filter((r) => r.status !== "running" && Date.now() - new Date(r.ended || r.started) < RECENT_MS).slice(0, RECENT_MAX);
  const forget = (e, id) => { e.stopPropagation(); api("DELETE", `/runs/${encodeURIComponent(id)}`).then(() => setRuns((rs) => rs.filter((r) => r.id !== id))).catch(() => {}); };
  const item = (r) => html`<div key=${r.id} class=${"wf run " + r.status} onDoubleClick=${() => openRunWindow(r.id)}
      title=${`${r.workflow}\n${t("dossier :")} ${r.directory}\nlogs: ${r.log}\n${STATUS_TEXT[r.status] || r.status}${r.error ? " : " + r.error : ""}\n\n${t("Double-clic pour suivre en direct")}`}>
    <span class="dot"></span><span class="rname">${r.name}</span><span class="when">${hhmm(r.started)}</span>
    ${r.status !== "running" && html`<span class="x" title=${t("retirer de la liste")} onClick=${(e) => forget(e, r.id)}>×</span>`}</div>`;
  return html`<div class="runs">
    <h2>${t("En cours d'exécution")}</h2>
    <div class="grow">
      ${running.length ? running.map(item) : html`<div class="empty">${t("Aucun workflow en cours. Lance-en un avec ▶ Exécuter ou")} <code>execute_workflow.py</code>.</div>`}
      ${recent.length > 0 && html`<div class="sub">${t("Récents")}</div>${recent.map(item)}`}
    </div></div>`;
}

// Language of the interface (`i18n.js`); picking one reloads the page.
function LanguageSelect() {
  return html`<select class="language" title=${t("Langue")} value=${language} onChange=${(e) => setLanguage(e.target.value)}>
    ${Object.entries(LANGUAGES).map(([code, name]) => html`<option key=${code} value=${code}>${name}</option>`)}</select>`;
}

// The workflows as a tree: those of the directory first, then one group per folder
// (`folder/name`), in the order the server lists them.
const FOLDER_SEPARATOR = "/";
function groupByFolder(names) {
  const groups = [{ folder: "", names: [] }];
  for (const name of names) {
    const cut = name.indexOf(FOLDER_SEPARATOR);
    const folder = cut < 0 ? "" : name.slice(0, cut);
    let group = groups.find((g) => g.folder === folder);
    if (!group) { group = { folder, names: [] }; groups.push(group); }
    group.names.push(name);
  }
  return groups;
}

// Folders the user closed, kept in the browser.
const CLOSED_FOLDERS_KEY = "closedFolders";
function useClosedFolders() {
  const [closed, setClosed] = useState(() => {
    try { return JSON.parse(localStorage.getItem(CLOSED_FOLDERS_KEY) || "[]"); } catch { return []; }
  });
  const toggle = (folder) => setClosed((old) => {
    const next = old.includes(folder) ? old.filter((f) => f !== folder) : [...old, folder];
    localStorage.setItem(CLOSED_FOLDERS_KEY, JSON.stringify(next));
    return next;
  });
  return [closed, toggle];
}

function WorkflowItem({ name, current, onSelect, onDelete, inFolder }) {
  const label = inFolder ? name.slice(name.indexOf(FOLDER_SEPARATOR) + 1) : name;
  return html`<div class=${"wf" + (inFolder ? " infolder" : "") + (name === current ? " on" : "")} onClick=${() => onSelect(name)} title=${name}>
    <span>${label}</span>
    <span class="x" title=${t("supprimer")} onClick=${(e) => { e.stopPropagation(); onDelete(name); }}>×</span>
  </div>`;
}

function WorkflowList({ names, current, onSelect, onCreate, onDelete, folder, onOpenFolder }) {
  const [name, setName] = useState("");
  const [closed, toggleFolder] = useClosedFolders();
  const input = useRef(null);
  // "+" of a folder: the new workflow's name starts with that folder.
  const createIn = (e, folder) => { e.stopPropagation(); setName(folder + FOLDER_SEPARATOR); input.current?.focus(); };
  const item = (n, inFolder) => html`<${WorkflowItem} key=${n} name=${n} current=${current} onSelect=${onSelect} onDelete=${onDelete} inFolder=${inFolder} />`;
  return html`<div class="pane">
    <h2 class="listhead">Workflows <${LanguageSelect} /></h2>
    <${FolderBar} folder=${folder} onOpen=${onOpenFolder} />
    <form class="row" onSubmit=${(e) => { e.preventDefault(); if (name.trim()) { onCreate(name.trim()); setName(""); } }}>
      <input ref=${input} placeholder=${t("nouveau workflow")} title=${t("nom, ou dossier/nom pour le créer dans un dossier")} value=${name} onInput=${(e) => setName(e.target.value)} />
      <button>+</button>
    </form>
    <div class="grow">${groupByFolder(names).map((group) => group.folder === ""
      ? group.names.map((n) => item(n, false))
      : html`<div key=${"folder:" + group.folder}>
          <div class="folder" onClick=${() => toggleFolder(group.folder)}>
            <span class="caret">${closed.includes(group.folder) ? "▸" : "▾"}</span>
            <span class="fname">${group.folder}</span>
            <span class="count">${group.names.length}</span>
            <span class="x" title=${t("nouveau workflow dans ce dossier")} onClick=${(e) => createIn(e, group.folder)}>+</span>
          </div>
          ${!closed.includes(group.folder) && group.names.map((n) => item(n, true))}
        </div>`)}</div>
    <${RunList} />
  </div>`;
}

// Whether the effort picker is off: no effort for this client/model, or a client that needs
// a model first.
function effortDisabled(info, cfg, efforts) {
  return !efforts.length || (info.effort_requires_model && !cfg.model);
}

// Chat harness settings ({client, model, effort}), kept in the browser across workflows.
function useChatSettings(clients) {
  const [cfg, setCfg] = useState(() => {
    try { return { client: "claude", model: "", effort: "", ...JSON.parse(localStorage.getItem("chatClient") || "{}") }; }
    catch { return { client: "claude", model: "", effort: "" }; }
  });
  const [listed, setListed] = useState({});
  useEffect(() => { localStorage.setItem("chatClient", JSON.stringify(cfg)); }, [cfg]);
  useEffect(() => {
    if (!cfg.client || listed[cfg.client]) return;
    api("GET", `/clients/${cfg.client}/models`)
      .then((r) => setListed((l) => ({ ...l, [cfg.client]: r })))
      .catch(() => setListed((l) => ({ ...l, [cfg.client]: { models: [], efforts: {} } })));
  }, [cfg.client]);
  const info = clients.find((c) => c.name === cfg.client) || { models: [], efforts: [] };
  const { models: listedModels = [], efforts: byModel = {} } = listed[cfg.client] || {};
  const models = [...new Set([...listedModels, ...info.models])];
  // Efforts of the chosen model: a harness listing one model per effort (Cursor) gives them
  // per model; a listed model without variants takes none; otherwise the client's levels.
  const perModel = Object.keys(byModel).length > 0;
  const efforts = !perModel || !cfg.model ? info.efforts
    : byModel[cfg.model] || (listedModels.includes(cfg.model) ? [] : info.efforts);
  return { cfg, setCfg, info, models, efforts };
}

function ChatSettings({ clients, cfg, setCfg, info, models, efforts }) {
  const set = (k) => (e) => setCfg((c) => ({ ...c, [k]: e.target.value }));
  const effortOff = effortDisabled(info, cfg, efforts);
  return html`<div class="row chatcfg">
    <label>Client
      <select value=${cfg.client} onChange=${(e) => setCfg({ client: e.target.value, model: "", effort: "" })}>
        ${clients.map((c) => html`<option key=${c.name} value=${c.name}>${c.name}</option>`)}
      </select></label>
    <label>${t("Modèle")}
      <input list="chat-models" placeholder=${t("par défaut")} value=${cfg.model} onInput=${set("model")} />
      <datalist id="chat-models">${models.map((m) => html`<option key=${m} value=${m} />`)}</datalist></label>
    <label title=${effortOff && efforts.length ? t("choisis d'abord un modèle") : ""}>Effort
      <select value=${effortOff ? "" : cfg.effort} disabled=${effortOff} onChange=${set("effort")}>
        <option value="">${efforts.length ? t("par défaut")
          : info.efforts.length ? t("non supporté par ce modèle") : t("non supporté")}</option>
        ${efforts.map((x) => html`<option key=${x} value=${x}>${x}</option>`)}
      </select></label>
  </div>`;
}

// Assistant replies are Markdown; the HTML marked produces is sanitized (no raw HTML,
// scripts or event handlers from the reply reach the page).
// Links open in a new tab, so that clicking one does not leave the designer.
DOMPurify.addHook("afterSanitizeAttributes", (node) => {
  if (node.tagName === "A" && node.hasAttribute("href")) {
    node.setAttribute("target", "_blank"); node.setAttribute("rel", "noopener noreferrer");
  }
});
// Code blocks are highlighted in their language (```python ...).
marked.use(markedHighlight({ emptyLangClass: "hljs", langPrefix: "hljs language-", highlight: highlightCode }));
function Markdown({ text }) {
  const __html = DOMPurify.sanitize(marked.parse(text || "", { gfm: true, breaks: true }));
  return html`<div class="md" dangerouslySetInnerHTML=${{ __html }} />`;
}

// Tools the agent used for one reply: MCP ones (e.g. the metaagentic server) or built into the harness.
function ToolCalls({ tools }) {
  if (!tools.length) return html`<div class="tools none">${t("Aucun outil utilisé")}</div>`;
  const mcp = tools.filter((tool) => tool.server).length;
  const builtin = tools.length - mcp;
  const counts = [mcp && `${mcp} MCP`, builtin && t(builtin > 1 ? "{n} intégrés" : "{n} intégré", { n: builtin })].filter(Boolean);
  const builtinLabel = t("intégré");
  const failed = tools.filter((tool) => tool.error).length;
  return html`<details class="tools">
    <summary>${t(tools.length > 1 ? "{n} outils utilisés" : "{n} outil utilisé", { n: tools.length })} (${counts.join(", ")})${failed ? html` · <span class="bad">${t("{n} en erreur", { n: failed })}</span>` : ""}</summary>
    <ul>${tools.map((tool, i) => {
      const args = JSON.stringify(tool.input || {});
      return html`<li key=${i} class=${tool.error ? "bad" : ""} title=${tool.error || JSON.stringify(tool.input || {}, null, 2)}>
        <span class=${"src " + (tool.server ? "mcp" : "builtin")}>${tool.server ? `MCP ${tool.server}` : builtinLabel}</span>
        <b>${tool.name}</b> <span class="args">${args.length > 80 ? args.slice(0, 79) + "…" : args}</span>
        ${tool.error && html`<div class="bad">${tool.error}</div>`}</li>`;
    })}</ul>
  </details>`;
}

function Chat({ state, onUpdate, setError, clients }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const settings = useChatSettings(clients);
  const end = useRef();
  useEffect(() => { end.current?.scrollIntoView(); }, [state?.chat, busy]);
  const send = async (e) => {
    e.preventDefault();
    if (!text.trim() || busy) return;
    const message = text; setText(""); setBusy(true); setError("");
    onUpdate({ ...state, chat: [...state.chat, { role: "user", content: message }] });
    const { client, model, effort } = settings.cfg, before = JSON.stringify(state.workflow);
    const effortOn = !effortDisabled(settings.info, settings.cfg, settings.efforts)
      && settings.efforts.includes(effort);
    try {
      const s = await api("POST", `${workflowUrl(state.name)}/chat`, { message, client, model, effort: effortOn ? effort : "" });
      onUpdate(s, JSON.stringify(s.workflow) !== before);  // the reply edited the workflow: arrange it
    }
    catch (err) { setError(err.message); }
    setBusy(false);
  };
  // Empties the conversation: the agent only sees this history, so the next message starts fresh.
  const clear = async () => {
    if (!state?.chat.length || busy || !confirm(t("Vider la conversation ?"))) return;
    setError("");
    try { onUpdate(await api("DELETE", `${workflowUrl(state.name)}/chat`)); }
    catch (err) { setError(err.message); }
  };
  return html`<div class="pane">
    <h2 class="chathead">Conversation
      <button title=${t("Vider la conversation (le workflow n'est pas modifié)")} disabled=${!state?.chat.length || busy}
        onClick=${clear}>${t("Vider")}</button></h2>
    <${ChatSettings} clients=${clients} ...${settings} />
    <div class="msgs">
      ${state?.chat.map((m, i) => html`<div key=${i} class=${"msg " + m.role}>
        ${m.role === "assistant" ? html`<${Markdown} text=${m.content} />` : m.content}</div>
        ${m.tools && html`<${ToolCalls} key=${"tools" + i} tools=${m.tools} />`}`)}
      ${busy && html`<div class="msg assistant pending">…</div>`}
      <div ref=${end}></div>
    </div>
    <form class="row" onSubmit=${send}>
      <textarea rows="3" disabled=${!state} placeholder=${t("Décris le workflow à créer ou modifier (Entrée pour envoyer)")}
        value=${text} onInput=${(e) => setText(e.target.value)}
        onKeyDown=${(e) => { if (e.key === "Enter" && !e.shiftKey) send(e); }} />
      <button class="primary" disabled=${!state || busy}>${t("Envoyer")}</button>
    </form>
  </div>`;
}

// Live view of a run: step keys of the graph ("box/step") from the step ids of the events, whose
// for-each runs are numbered ("each[2]/step" -> "each/step").
const graphKey = (id) => id.split("/").map((p) => p.replace(/\[\d+\]$/, "")).join("/");

// Status of each step from the events: running between "enter" and its "output"; steps still
// running when the run ended failed with it (or were interrupted).
function liveState(events, status) {
  const nodes = {}, edges = {}, running = new Set();
  let last = null;
  const node = (k) => nodes[k] || (nodes[k] = { visits: 0, running: 0, outputs: [], status: "idle", metrics: null });
  // What the whole run cost so far: the sum of its top-level steps (a box already counts its own).
  let total = null;
  for (const e of events) {
    const k = graphKey(e.step), n = node(k);
    if (e.event === "enter") { n.visits++; running.add(e.step); }
    else if (e.event === "output") { running.delete(e.step); n.outputs.push(e); }
    else if (e.event === "metrics") {
      n.metrics = addMetrics(n.metrics, e.target);
      if (!e.step.includes("/")) total = addMetrics(total, e.target);
    }
    else if (e.event === "transition") { running.delete(e.step); last = k + ">" + e.label; edges[last] = (edges[last] || 0) + 1; }
  }
  for (const id of running) node(graphKey(id)).running++;
  const ended = status && status !== "running";
  for (const n of Object.values(nodes))
    n.status = n.running ? (!ended ? "running" : status === "interrupted" ? "stopped" : "failed")
      : n.visits ? "done" : "idle";
  return { nodes, edges, last: ended ? null : last, total };
}

// Metrics of steps ({seconds, usage: {input_tokens, output_tokens, cache_read_tokens,
// cache_write_tokens, cost_usd}}, see clients/usage.py) added up: a step run several times, the
// elements of a for-each, the steps of a run.
const USAGE_FIELDS = ["input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "cost_usd"];
function addMetrics(sum, metrics) {
  const result = { seconds: (sum?.seconds || 0) + (metrics?.seconds || 0), usage: sum?.usage ? { ...sum.usage } : null };
  if (metrics?.usage) {
    result.usage = result.usage || {};
    for (const field of USAGE_FIELDS)
      if (metrics.usage[field] != null) result.usage[field] = (result.usage[field] || 0) + metrics.usage[field];
  }
  return result;
}
// A step gets a metrics line in the journal when it used tokens or took some time (not the
// initial and final steps), like the [metrics] lines of run.log.
const SECONDS_WORTH_SHOWING = 0.1;
const metricsWorthShowing = (m) => !!m && (!!m.usage || m.seconds >= SECONDS_WORTH_SHOWING);
const formatSeconds = (seconds) => seconds < 60 ? `${seconds.toFixed(1)} s`
  : seconds < 3600 ? `${Math.floor(seconds / 60)} min ${Math.round(seconds % 60)} s`
  : `${Math.floor(seconds / 3600)} h ${Math.floor(seconds / 60) % 60} min`;
const formatCount = (n) => (n || 0).toLocaleString();
const formatCost = (usd) => `$${usd < 0.01 ? usd.toFixed(4) : usd.toFixed(2)}`;
function tokensText(usage) {
  if (!usage) return "";
  const cache = (usage.cache_read_tokens || 0) + (usage.cache_write_tokens || 0);
  return t("{input} en entrée / {output} en sortie", { input: formatCount(usage.input_tokens), output: formatCount(usage.output_tokens) })
    + (cache ? t(" (+{n} en cache)", { n: formatCount(cache) }) : "");
}
// One line: "12.3 s · 1,200 in / 300 out tokens · $0.0123".
function metricsText(metrics) {
  if (!metrics) return "";
  const parts = [formatSeconds(metrics.seconds || 0)];
  if (metrics.usage) parts.push(t("tokens : {tokens}", { tokens: tokensText(metrics.usage) }));
  if (metrics.usage?.cost_usd != null) parts.push(formatCost(metrics.usage.cost_usd));
  return parts.join(" · ");
}
const badgeText = (st) => st.status === "running" ? (st.running > 1 ? `▶ ${st.running}` : "▶")
  : st.status === "failed" ? "✗" : st.status === "stopped" ? "■" : st.visits > 1 ? `✓ ×${st.visits}` : "✓";
const badgeW = (st) => 14 + 8 * [...badgeText(st)].length;
const STEP_STATUS_TEXT = { running: t("en cours"), done: t("terminée"), failed: t("en échec"), stopped: t("interrompue"), idle: t("pas encore exécutée") };
const liveTitle = (st) => `${STEP_STATUS_TEXT[st.status]}`
  + `\n${t(st.visits > 1 ? "{n} exécutions" : "{n} exécution", { n: st.visits })}${st.running > 1 ? t(", {n} en parallèle", { n: st.running }) : ""}`;
// Tooltip of a step of the live graph: its status, then what it cost.
const liveTooltip = (st) => liveTitle(st) + (st.metrics ? `\n${metricsText(st.metrics)}` : "");

// Data shown as text: a plain-text result ({"output": text}) as that text, else indented JSON.
const asText = (v) => v && typeof v === "object" && !Array.isArray(v) && Object.keys(v).length === 1 && typeof v.output === "string"
  ? v.output : typeof v === "string" ? v : JSON.stringify(v, null, 2);
const clock = (t) => new Date(t * 1000).toLocaleTimeString();
const short = (v, n = 90) => { const t = asText(v) ?? ""; const one = t.replace(/\s+/g, " "); return one.length > n ? one.slice(0, n - 1) + "…" : one; };

function EventLine({ e, onOpen }) {
  const openOutput = () => onOpen({ title: `${e.step} · ${clock(e.t)}`, value: e.target });
  const body = e.event === "enter" ? html`<b>${e.step}</b>`
    : e.event === "output" ? html`<b>${e.step}</b> → <span class="out" onClick=${openOutput} title=${t("voir le JSON complet")}>${short(e.target)}</span>`
    : e.event === "transition" ? html`<b>${e.step}</b> <span class="lbl">--${e.label}--></span> ${e.target}`
    : e.event === "metrics" ? html`<b>${e.step}</b> <span class="lbl">${metricsText(e.target)}</span>`
    : e.event === "reused" ? html`<b>${e.step}</b> <span class="lbl">${t("sortie reprise du run précédent")}</span>`
    : html`<b>${e.step}</b> <span class="out">${short(e.target)}</span>`;
  return html`<div class=${"ev " + e.event}><span class="t">${clock(e.t)}</span><span class="k">${{ enter: "▶", output: "✓", transition: "↦", debug: "debug", metrics: "⏱", reused: "↺" }[e.event] || e.event}</span> ${body}</div>`;
}

// Full JSON of a step's data, indented, with keys, strings, numbers and literals colored.
const JSON_TOKEN = /("(?:\\.|[^"\\])*")(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g;
const fullJson = (value) => JSON.stringify(value, null, 2) ?? "null";

function tokenClass(match) {
  if (match[1]) return match[2] ? "key" : "str";
  if (match[3]) return "lit";
  return "num";
}

function highlightJson(text) {
  const pieces = [];
  let position = 0;
  for (const match of text.matchAll(JSON_TOKEN)) {
    pieces.push(text.slice(position, match.index));
    pieces.push(html`<span class=${"j-" + tokenClass(match)}>${match[0]}</span>`);
    position = match.index + match[0].length;
  }
  pieces.push(text.slice(position));
  return pieces;
}

function JsonBlock({ value }) {
  return html`<pre class="json">${highlightJson(fullJson(value))}</pre>`;
}

function CopyButton({ text }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };
  return html`<button class="small" onClick=${copy} title=${t("copier le JSON")}>${copied ? t("copié ✓") : t("copier")}</button>`;
}

// Data of a step: as text by default (a plain-text result shows as that text), or its full JSON;
// "agrandir" opens the full JSON in a dialog.
function DataView({ value, title, onOpen }) {
  const [asJson, setAsJson] = useState(false);
  const text = asText(value);
  const json = fullJson(value);
  const textDiffersFromJson = text !== json;
  return html`<div class="dataview">
    <div class="datatools">
      ${textDiffersFromJson && html`<button class=${"small" + (asJson ? "" : " on")} onClick=${() => setAsJson(false)}>${t("texte")}</button>
        <button class=${"small" + (asJson ? " on" : "")} onClick=${() => setAsJson(true)}>JSON</button>`}
      <span class="grow"></span>
      <${CopyButton} text=${json} />
      <button class="small" onClick=${() => onOpen({ title, value })} title=${t("voir le JSON complet")}>${t("agrandir ⤢")}</button>
    </div>
    ${asJson || !textDiffersFromJson ? html`<${JsonBlock} value=${value} />` : html`<pre>${text}</pre>`}
  </div>`;
}

// Dialog showing the full JSON of one piece of data; Escape or a click outside closes it.
function JsonDialog({ title, value, onClose }) {
  useEffect(() => {
    const closeOnEscape = (event) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [onClose]);
  const stopClick = (event) => event.stopPropagation();
  return html`<div class="overlay" onClick=${onClose}>
    <div class="jsondialog" onClick=${stopClick}>
      <div class="row0"><h3>${title}</h3><span class="grow"></span>
        <${CopyButton} text=${fullJson(value)} /><button onClick=${onClose} title=${t("fermer (Échap)")}>×</button></div>
      <${JsonBlock} value=${value} />
    </div>
  </div>`;
}

// Window following one run (opened from the run list): the workflow as it was when the run
// started, its steps colored by status, and, beside it, the outputs of the selected step and
// the journal of the run. Polls `/api/runs/<id>?since=N` while the run is in progress.
const POLL_MS = 1000;
function RunView({ id }) {
  const [data, setData] = useState(null);
  const [events, setEvents] = useState([]);
  const [positions, setPositions] = useState({});
  const [selected, setSelected] = useState(null);
  const [error, setError] = useState("");
  // Data shown in the full JSON dialog: { title, value }, or null when it is closed.
  const [opened, setOpened] = useState(null);
  const closeDialog = useCallback(() => setOpened(null), []);
  // Questions of the run's scripts waiting for an answer (runs launched from the designer).
  const [questions, setQuestions] = useState([]);
  const [canStop, setCanStop] = useState(false);
  const offset = useRef(0);
  const journal = useRef();
  useEffect(() => {
    let stop = false, timer;
    const poll = async () => {
      try {
        const r = await api("GET", `/runs/${encodeURIComponent(id)}?since=${offset.current}`);
        if (stop) return;
        // Always arranged, so the run is readable whatever the designer's own layout.
        if (r.workflow) setPositions(arrangeAll(r.workflow));
        setData((d) => ({ ...d, ...(r.workflow ? { workflow: r.workflow, input: r.input } : {}), run: r.run }));
        offset.current = r.next;
        if (r.events.length) setEvents((es) => [...es, ...r.events]);
        setQuestions(r.questions || []);
        setCanStop(!!r.can_stop);
        setError("");
        if (r.run.status === "running") timer = setTimeout(poll, POLL_MS);
      } catch (e) { if (!stop) { setError(e.message); timer = setTimeout(poll, 3 * POLL_MS); } }
    };
    poll();
    return () => { stop = true; clearTimeout(timer); };
  }, [id]);
  useEffect(() => { if (data?.run) document.title = `${questions.length ? "❓" : data.run.status === "running" ? "▶" : "■"} ${data.run.name} · MetaAgentic`; }, [data?.run?.status, questions.length]);
  const onAnswered = (questionId) => setQuestions((waiting) => waiting.filter((question) => question.id !== questionId));
  const stopRun = async () => {
    if (!confirm(t("Arrêter ce run ?"))) return;
    try { await api("POST", `/runs/${encodeURIComponent(id)}/stop`); setCanStop(false); } catch (e) { setError(e.message); }
  };
  // Runs the workflow again in a new run: the steps that gave an output in this one give it
  // back (replay.py), so it goes on from the step that failed. This window then follows it.
  const resumeRun = async () => {
    try {
      const { id: newRunId } = await api("POST", `/runs/${encodeURIComponent(id)}/resume`);
      window.location.href = runWindowUrl(newRunId);
    } catch (e) { setError(e.message); }
  };
  const [follow, setFollow] = useState(true);
  useEffect(() => { if (follow && journal.current) journal.current.scrollTop = journal.current.scrollHeight; }, [events, selected, follow]);
  if (!data?.workflow) return html`<div class="runview"><div class="settings">${error || t("Chargement…")}</div></div>`;
  const run = data.run, live = liveState(events, run.status);
  const st = selected && (live.nodes[selected] || { status: "idle", visits: 0, outputs: [], running: 0 });
  const isShownInJournal = (e) => e.event !== "metrics" || metricsWorthShowing(e.target);
  const ofSelectedStep = (e) => graphKey(e.step) === selected || graphKey(e.step).startsWith(selected + "/");
  const shown = events.filter((e) => isShownInJournal(e) && (!selected || ofSelectedStep(e)));
  // Once the run ended, run.json holds the total (its duration is the whole run's).
  const totalMetrics = run.metrics || live.total;
  const since = (a, b) => { const s = Math.round(((b ? new Date(b) : new Date()) - new Date(a)) / 1000);
    return s < 60 ? `${s} s` : s < 3600 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${Math.floor(s / 3600)} h ${Math.floor(s / 60) % 60} min`; };
  return html`<div class="runview">
    <div class="runhead">
      <span class=${"status " + run.status}><span class="dot"></span>${STATUS_TEXT[run.status] || run.status}</span>
      <b>${run.name}</b>
      <span class="dim">${t("démarré à {time}", { time: new Date(run.started).toLocaleTimeString() })} · ${since(run.started, run.ended)}</span>
      ${run.resumed_from && html`<a class="dim" href=${runWindowUrl(run.resumed_from)} title=${t("Run repris par celui-ci")}>${t("reprend {id}", { id: run.resumed_from })}</a>`}
      ${totalMetrics?.usage && html`<span class="dim usage" title=${t("Tokens de toutes les étapes du run")}>
        ${t("tokens : {tokens}", { tokens: tokensText(totalMetrics.usage) })}${totalMetrics.usage.cost_usd != null ? ` · ${formatCost(totalMetrics.usage.cost_usd)}` : ""}</span>`}
      <span class="grow"></span>
      ${canStop && run.status === "running" && html`<button onClick=${stopRun} title=${t("Arrête le run et les scripts ou agents qu'il exécute")}>${t("■ Arrêter")}</button>`}
      ${(run.status === "failed" || run.status === "interrupted") && html`<button onClick=${resumeRun}
        title=${t("Relance le workflow dans un nouveau run : les étapes déjà passées redonnent leur sortie au lieu de s'exécuter, il reprend à l'étape qui a échoué")}>${t("↻ Reprendre")}</button>`}
      <span class="dim path" title=${`${t("workflow :")} ${run.workflow}\n${t("dossier :")} ${run.directory}\nlogs: ${run.log}`}><bdi>${run.workflow}</bdi></span>
    </div>
    ${error && html`<div class="err">${error}</div>`}
    <div class="runbody">
      <div class="pane right" style=${{ display: "flex" }}>
        <${Graph} state=${{ name: id, workflow: data.workflow }} positions=${positions} setPositions=${setPositions} savePositions=${() => {}}
          selected=${selected} setSelected=${setSelected} edgeSel=${null} setEdgeSel=${() => {}} run=${() => Promise.resolve()} kinds=${[]} live=${live} />
      </div>
      <div class="pane runside">
        ${run.status === "running" && html`<${QuestionPanel} runId=${id} questions=${questions} onAnswered=${onAnswered} />`}
        ${st ? html`<div class="settings stepinfo">
          <div class="row0"><h3>${selected}</h3><button onClick=${() => setSelected(null)} title=${t("voir tout le run")}>×</button></div>
          <div class=${"status " + st.status}>${liveTitle(st)}</div>
          ${st.metrics && html`<div class="metrics" title=${t("Total de toutes ses exécutions (sous-étapes comprises)")}>
            <div>${t("Durée : {value}", { value: formatSeconds(st.metrics.seconds || 0) })}</div>
            ${st.metrics.usage && html`<div>${t("Tokens : {value}", { value: tokensText(st.metrics.usage) })}</div>`}
            ${st.metrics.usage?.cost_usd != null && html`<div>${t("Coût : {value}", { value: formatCost(st.metrics.usage.cost_usd) })}</div>`}
          </div>`}
          ${st.outputs.length ? html`<label>${t("Sorties (la plus récente d'abord)")}</label>
            ${st.outputs.slice(-20).reverse().map((o, i) => html`<details key=${o.t + o.step} open=${i === 0} class="output">
              <summary>${clock(o.t)}${o.step !== selected ? ` · ${o.step}` : ""}</summary>
              <${DataView} value=${o.target} title=${`${o.step} · ${clock(o.t)}`} onOpen=${setOpened} /></details>`)}`
          : html`<div class="dim">${t("Pas encore de sortie.")}</div>`}
        </div>` : html`<div class="settings stepinfo">
          <div class="dim">${t("Clique sur une étape pour voir ses sorties.")}</div>
          <details><summary>${t("Entrée")}</summary><${DataView} value=${data.input} title=${t("Entrée")} onOpen=${setOpened} /></details>
          ${run.status === "done" && html`<details open><summary>${t("Résultat")}</summary><${DataView} value=${run.result} title=${t("Résultat")} onOpen=${setOpened} /></details>`}
          ${run.error && html`<div class="err">${run.error}</div>`}
        </div>`}
        <h2 class="chathead">${t("Journal")}${selected ? ` · ${selected}` : ""}
          <label class="follow"><input type="checkbox" checked=${follow} onChange=${(e) => setFollow(e.target.checked)} /> ${t("suivre")}</label></h2>
        <div class="journal" ref=${journal}>${shown.slice(-500).map((e, i) => html`<${EventLine} key=${i} e=${e} onOpen=${setOpened} />`)}</div>
      </div>
    </div>
    ${opened && html`<${JsonDialog} title=${opened.title} value=${opened.value} onClose=${closeDialog} />`}
  </div>`;
}

// SVG path through the points, with rounded corners.
function rounded(pts, r = 10) {
  const toward = ([x, y], [tx, ty]) => { const d = Math.hypot(tx - x, ty - y) || 1, k = Math.min(r, d / 2) / d; return `${x + (tx - x) * k},${y + (ty - y) * k}`; };
  return `M${pts[0]}` + pts.slice(1, -1).map((p, i) => ` L${toward(p, pts[i])} Q${p} ${toward(p, pts[i + 2])}`).join("") + ` L${pts[pts.length - 1]}`;
}
const pathOf = (prefix) => prefix.split("/").filter(Boolean);
const levelOf = (wf, prefix) => { let w = wf; for (const id of pathOf(prefix)) { const st = w?.steps.find((x) => x.id === id); if (!hasInner(st)) return null; w = st.workflow; } return w; };
const splitKey = (key) => { const i = key.lastIndexOf("/"); return { prefix: key.slice(0, i + 1), id: key.slice(i + 1) }; };

// `live` (run view, read-only): status of each step key ({status, visits, running}) under `nodes`,
// transitions taken under `edges` ("key>label": count) and the latest one under `last`.
// Each change of `arrangeKey` (after a chat reply that edited the workflow) arranges the graph.
function Graph({ state, positions, setPositions, savePositions, selected, setSelected, edgeSel, setEdgeSel, run, kinds, live, arrangeKey, actions }) {
  const ro = !!live;
  const [mode, setMode] = useState("graph");
  const [kind, setKind] = useState("agentic");
  const drag = useRef(null);
  const [link, setLink] = useState(null);
  const [ghost, setGhost] = useState(null);
  const [rt, setRt] = useState(null);
  const [view, setViewBox] = useState({ x: 0, y: 0, w: 900, h: 900 });
  const pan = useRef(null);
  const svg = useRef();
  const wf = state.workflow;
  const pos = (key) => positions[key] || { x: 40, y: 40 };

  const fit = (p = positions) => {
    if (!svg.current) return;
    const items = wf.steps.map((s) => ({ p: p[s.id], z: stepSize(s, "", p) })).filter((i) => i.p); if (!items.length) return;
    const x0 = Math.min(...items.map((i) => i.p.x)) - 40, y0 = Math.min(...items.map((i) => i.p.y)) - 40;
    const w = Math.max(...items.map((i) => i.p.x + i.z.w)) + 100 - x0, h = Math.max(...items.map((i) => i.p.y + i.z.h)) + 60 - y0;
    const r = svg.current.getBoundingClientRect(), k = Math.max(w / r.width, h / r.height, 0.2);
    setViewBox({ x: x0 - (r.width * k - w) / 2, y: y0, w: r.width * k, h: r.height * k });
  };
  const doArrange = () => { const p = arrangeAll(wf); setPositions(p); savePositions(p); fit(p); };
  const zoom = (f, cx, cy) => setViewBox((v) => ({ x: cx - (cx - v.x) * f, y: cy - (cy - v.y) * f, w: v.w * f, h: v.h * f }));
  useEffect(() => {
    const el = svg.current; if (!el) return;
    const wheel = (e) => { e.preventDefault(); const p = toPoint(e); zoom(e.deltaY < 0 ? 0.87 : 1.15, p.x, p.y); };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, [mode]);
  useEffect(() => { fit(); }, [state.name, mode]);
  useEffect(() => { if (arrangeKey) doArrange(); }, [arrangeKey]);
  useEffect(() => {
    const key = (e) => {
      if (ro) return;
      if (!["Delete", "Backspace"].includes(e.key) || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
      if (edgeSel) { e.preventDefault(); run({ op: "remove_transition", step: edgeSel.src, label: edgeSel.label }, pathOf(edgeSel.prefix)).then(() => setEdgeSel(null)); }
      else if (selected) { e.preventDefault(); const { prefix, id } = splitKey(selected); run({ op: "remove_step", step: id }, pathOf(prefix)).then(() => setSelected(null)); }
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
    if (rt) setRt({ ...rt, to: toPoint(e) });
    const d = drag.current; if (!d) return; const p = toPoint(e);
    if (!d.moved && Math.hypot(p.x - d.start.x, p.y - d.start.y) < 4) return;
    d.moved = true;
    setGhost({ x: p.x - d.offX, y: p.y - d.offY, w: d.w, h: d.h, target: findTarget(p, d.key) });
  };
  // Deepest box under the point (excluding the dragged step and its content); root if none.
  const findTarget = (pt, dragKey) => {
    let best = { prefix: "", org: { x: 0, y: 0 }, rect: null };
    const walk = (lv, prefix, org) => {
      for (const s of lv.steps) {
        const key = prefix + s.id; if (!hasInner(s) || key === dragKey) continue;
        const p = pos(key), z = stepSize(s, prefix, positions), x = org.x + p.x, y = org.y + p.y;
        if (pt.x >= x && pt.x <= x + z.w && pt.y >= y && pt.y <= y + z.h) {
          best = { prefix: key + "/", org: { x: x + PAD, y: y + HEADER }, rect: { x, y, w: z.w, h: z.h } };
          walk(s.workflow, key + "/", best.org);
        }
      }
    };
    walk(wf, "", { x: 0, y: 0 });
    return best;
  };
  const drop = (e) => {
    const d = drag.current; drag.current = null; setGhost(null);
    if (!d || !d.moved) return;
    const p = toPoint(e), t = findTarget(p, d.key);
    const np = { x: Math.max(0, p.x - d.offX - t.org.x), y: Math.max(0, p.y - d.offY - t.org.y) };
    if (t.prefix === d.prefix) { const ps = { ...positions, [d.key]: np }; setPositions(ps); savePositions(ps); return; }
    if (d.kind === "initial" || d.kind === "final") return;
    const dest = levelOf(wf, t.prefix); let id = d.id, n = 2;
    while (dest.steps.some((s) => s.id === id)) id = `${d.id}_${n++}`;
    const ps = {};
    for (const [k, v] of Object.entries(positions)) {
      if (k === d.key) continue;
      if (k.startsWith(d.key + "/")) ps[t.prefix + id + k.slice(d.key.length)] = v; else ps[k] = v;
    }
    ps[t.prefix + id] = np;
    setPositions(ps);
    run({ op: "move_step", step: d.id, new_id: id, dest: pathOf(t.prefix) }, pathOf(d.prefix))
      .then(() => { savePositions(ps); setSelected(t.prefix + id); setEdgeSel(null); });
  };
  const connect = (prefix, dst) => {
    const src = link.src; setLink(null);
    const used = levelOf(wf, prefix).transitions[src] || {}; let label = "next", n = 2;
    while (label in used) label = `t${n++}`;
    run({ op: "add_transition", step: src, label, target: dst }, pathOf(prefix)).then(() => { setSelected(null); setEdgeSel({ prefix, src, label }); });
  };
  const onUp = (e) => { pan.current = null; if (link) setLink(null); if (rt) setRt(null); drop(e); };

  // Steps are added inside the selected box, else next to the selection, else at the root.
  const targetPrefix = () => {
    if (!selected) return "";
    const { prefix, id } = splitKey(selected);
    return hasInner(levelOf(wf, prefix)?.steps.find((s) => s.id === id)) ? selected + "/" : prefix;
  };
  const addStep = () => {
    const prefix = targetPrefix(), lv = levelOf(wf, prefix);
    const ids = new Set(lv.steps.map((s) => s.id));
    let i = 1; while (ids.has(`${kind}${i}`)) i++;
    const id = `${kind}${i}`;
    const final = lv.steps.find((s) => s.kind === "final");
    const step = { kind, id, ...defaults(kind) };
    const wiring = kind === "final" ? {} : { next: final ? final.id : lv.steps[0].id };
    setPositions((ps) => ({ ...ps, [prefix + id]: { x: 20 + 30 * (i % 5), y: 20 + 30 * (i % 5) },
      ...(hasInner(step) ? { [prefix + id + "/start"]: { x: 0, y: 0 }, [prefix + id + "/end"]: { x: 0, y: NODE_H + 70 } } : {}) }));
    run({ op: "add_step", step, wiring }, pathOf(prefix)).then(() => setSelected(prefix + id));
  };

  // Edge geometry. An edge leaves the bottom of its source and enters the top of its target when the
  // target lies below; otherwise (loops, steps side by side) it uses their left/right sides. Edges
  // detour around the sibling steps/boxes lying on the way (obstacles).
  const edgePath = (e, prefix, sz, lv) => {
    const a = pos(prefix + e.src), b = pos(prefix + e.dst), za = sz[e.src], zb = sz[e.dst];
    if (e.src === e.dst) return { d: `M${a.x + za.w},${a.y + 14} c50,-10 50,34 0,24`, lx: a.x + za.w + 34, ly: a.y + za.h / 2, ex: a.x + za.w, ey: a.y + 38 };
    const obs = lv.steps.filter((s) => s.id !== e.src && s.id !== e.dst).map((s) => { const p = pos(prefix + s.id), z = sz[s.id]; return { x: p.x - 12, y: p.y - 8, r: p.x + z.w + 12, b: p.y + z.h + 8 }; });
    const hits = (x1, y1, x2, y2) => obs.filter((o) => { for (let t = 0; t <= 1; t += 0.05) {
      const px = x1 + (x2 - x1) * t, py = y1 + (y2 - y1) * t; if (px >= o.x && px <= o.r && py >= o.y && py <= o.b) return true; } return false; });
    // Point of a step's right (dir 1) or left (-1) side, as close to height `y` as its shape allows.
    const kind = Object.fromEntries(lv.steps.map((s) => [s.id, s.kind]));
    const side = (id, p, z, dir, y) => kind[id] === "initial" ? [p.x + z.w / 2 + dir * 18, p.y + z.h - 18]
      : kind[id] === "final" ? [p.x + z.w / 2 + dir * 19, p.y + 20]
      : [dir > 0 ? p.x + z.w : p.x, Math.min(Math.max(y, p.y + NODE_H / 2), p.y + z.h - NODE_H / 2)];
    const sides = (da, db) => { const pa = side(e.src, a, za, da, b.y + zb.h / 2); return [pa, side(e.dst, b, zb, db, pa[1])]; };
    if (b.y >= a.y + za.h + 20) {
      const x1 = a.x + za.w / 2, y1 = a.y + za.h, x2 = b.x + zb.w / 2, y2 = b.y, k = Math.max(30, (y2 - y1) / 2);
      const hs = hits(x1, y1, x2, y2);
      if (!hs.length) return { d: `M${x1},${y1} C${x1},${y1 + k} ${x2},${y2 - k} ${x2},${y2}`, lx: (x1 + x2) / 2 + 4, ly: (y1 + y2) / 2, ex: x2, ey: y2 };
      // Detour: a vertical lane beside the obstacles, reached from the side of the step when the way is free.
      const left = Math.min(...hs.map((o) => o.x)) - 14, right = Math.max(...hs.map((o) => o.r)) + 14, mid = (x1 + x2) / 2;
      const wx = Math.abs(mid - left) < Math.abs(mid - right) ? left : right, dir = wx === right ? 1 : -1, j = 14;
      const [pa, pb] = sides(dir, dir), free = ([x, y]) => dir * (wx - x) > 0 && !hits(x, y, wx, y).length;
      const pts = [...(free(pa) ? [pa, [wx, pa[1]]] : [[x1, y1], [x1, y1 + j], [wx, y1 + j]]),
        ...(free(pb) ? [[wx, pb[1]], pb] : [[wx, y2 - j], [x2, y2 - j], [x2, y2]])];
      const [ex, ey] = pts[pts.length - 1];
      return { d: rounded(pts), lx: wx + dir * 6, ly: (y1 + y2) / 2, anchor: dir > 0 ? "start" : "end", ex, ey };
    }
    // Target beside the source: from the side facing it to the side facing back.
    const gap = 30, dir = b.x >= a.x + za.w + gap ? 1 : b.x + zb.w <= a.x - gap ? -1 : 0;
    if (dir) {
      const [[x1, y1], [x2, y2]] = sides(dir, -dir), k = Math.max(30, Math.abs(x2 - x1) / 2);
      return { d: `M${x1},${y1} C${x1 + dir * k},${y1} ${x2 - dir * k},${y2} ${x2},${y2}`, lx: (x1 + x2) / 2, ly: (y1 + y2) / 2 - 8, ex: x2, ey: y2 };
    }
    // Target above (or overlapping): loop through a vertical lane on the left or on the right, whichever is closer.
    const loop = (dir) => {
      const [[x1, y1], [x2, y2]] = sides(dir, dir), far = Math.max(dir * x1, dir * x2);
      let lane = far + 14;  // in a mirrored space when dir is -1, so that "further out" is always "greater"
      for (const o of obs) {
        const lo = Math.min(dir * o.x, dir * o.r) + 12, hi = lo + o.r - o.x - 24;  // the obstacle without its margin
        if (o.b >= Math.min(y1, y2) && o.y <= Math.max(y1, y2) && lo < lane && hi > far) lane = hi + 14;
      }
      return { out: lane - far, d: rounded([[x1, y1], [dir * lane, y1], [dir * lane, y2], [x2, y2]]),
        lx: dir * (lane + 6), ly: (y1 + y2) / 2, anchor: dir > 0 ? "start" : "end", ex: x2, ey: y2 };
    };
    const r = loop(1), l = loop(-1);
    return l.out < r.out ? l : r;
  };

  // Renders one level (edges + nodes); boxes recursively render their own level inside.
  // `org` is the absolute origin of this level's coordinate space.
  // Size of a screen pixel in graph units, so that the arrowhead grips stay easy to grab when zoomed out.
  const px = svg.current ? Math.max(1, view.w / (svg.current.clientWidth || view.w)) : 1;
  const renderLevel = (lv, prefix, org) => {
    const sz = Object.fromEntries(lv.steps.map((s) => [s.id, stepSize(s, prefix, positions)]));
    const edges = [];
    for (const [src, labels] of Object.entries(lv.transitions))
      for (const [label, dst] of Object.entries(labels)) if (sz[src] && sz[dst]) edges.push({ src, dst, label });
    const paths = edges.map((e) => edgePath(e, prefix, sz, lv));
    const isSel = (e) => edgeSel && edgeSel.prefix === prefix && edgeSel.src === e.src && edgeSel.label === e.label;
    const pickEdge = (e) => (ev) => { ev.stopPropagation(); if (ro) return; setSelected(null); setEdgeSel({ prefix, src: e.src, label: e.label }); };
    const edgeKey = (e) => prefix + e.src + ">" + e.label;
    const taken = (e) => !ro ? "" : (live.last === edgeKey(e) ? " last" : live.edges[edgeKey(e)] ? " taken" : "");
    return html`<g>
      ${edges.map((e, i) => { const p = paths[i], on = isSel(e), pick = pickEdge(e);
        return html`<g key=${e.src + ">" + e.label}>
        <path class=${"edge" + (on ? " sel" : "") + taken(e)} d=${p.d} marker-end="url(#arrow)" />
        <path class="hit" d=${p.d} onMouseDown=${pick} />
        <text class=${"edge-label" + (on ? " sel" : "")} x=${p.lx} y=${p.ly} text-anchor=${p.anchor || "middle"} onMouseDown=${pick}>${e.label}</text></g>`; })}
      ${lv.steps.map((s) => { const key = prefix + s.id, p = pos(key), { w, h } = sz[s.id], isBox = hasInner(s);
        const inner = { x: org.x + p.x + PAD, y: org.y + p.y + HEADER };
        const st = ro && (live.nodes[key] || { status: "idle" });
        return html`
        <g key=${s.id} class=${`node ${s.kind} ${selected === key ? "sel" : ""} ${st ? "st-" + st.status : ""}`} transform=${`translate(${p.x},${p.y})`}
           onMouseDown=${(ev) => { if (ro) { ev.stopPropagation(); setSelected(key); return; } const pt = toPoint(ev); drag.current = { key, prefix, id: s.id, kind: s.kind, w, h, start: pt, offX: pt.x - org.x - p.x, offY: pt.y - org.y - p.y }; setSelected(key); setEdgeSel(null); ev.stopPropagation(); }}
           onMouseUp=${(ev) => { if (link && link.prefix === prefix && s.kind !== "initial") { ev.stopPropagation(); connect(prefix, s.id); }
             else if (rt && rt.prefix === prefix && s.kind !== "initial" && s.id !== rt.dst) { ev.stopPropagation(); const r = rt; setRt(null);
               run({ op: "retarget_transition", step: r.src, label: r.label, target: s.id }, pathOf(prefix)).then(() => setEdgeSel({ prefix, src: r.src, label: r.label })); } }}>
          <rect class="box" width=${w} height=${h} />
          ${s.kind === "initial" ? html`<circle class="marker" cx=${w / 2} cy=${h - 18} r="18" />
            <text x=${w / 2 + 28} y=${h - 12}>${s.id}</text>`
          : s.kind === "final" ? html`<circle class="marker-out" cx=${w / 2} cy="20" r="19" /><circle class="marker" cx=${w / 2} cy="20" r="11" />
            <text x=${w / 2 + 30} y="26">${s.id}</text>`
          : isBox ? html`<text class="k" x="12" y="22">${{ box: "box", workflow: "workflow" }[s.kind] || "∥ for each"} · ${s.id}</text>
            ${s.kind === "parallel_for_each" ? html`<text class="each" x=${w - 12} y="22" text-anchor="end"><title>${s.items}</title>${s.items.length > 22 ? s.items.slice(0, 21) + "…" : s.items}</text>`
            : s.kind === "workflow" && html`<text class="each" x=${w - 12} y="22" text-anchor="end"><title>${s.file || s.path}</title>${s.path.length > 22 ? "…" + s.path.slice(-21) : s.path}</text>`}`
          : s.kind === "agentic" ? (({ text, unset } = agentLine(s)) => html`
            <title>${`${s.id}\nclient: ${s.client || "claude"}\n${t("modèle :")} ${s.model || t("par défaut")}\neffort: ${s.effort || t("par défaut")}`}</title>
            <text class="k" x=${w / 2} y="22" text-anchor="middle">agentic · ${s.client || "claude"}</text>
            <text x=${w / 2} y="45" text-anchor="middle">${s.id}</text>
            <text class=${"agent" + (unset ? " unset" : "")} x=${w / 2} y="68" text-anchor="middle">${text}</text>`)()
          : html`<text class="k" x=${w / 2} y="22" text-anchor="middle">${s.kind}</text>
            <text x=${w / 2} y="45" text-anchor="middle">${s.id}</text>`}
          ${isBox && html`<g transform=${`translate(${PAD},${HEADER})`}>${renderLevel(s.workflow, key + "/", inner)}</g>`}
          ${st && st.visits > 0 && html`<g class="badge" transform=${s.kind === "initial" ? `translate(${w / 2 - 24},${h - 18})`
            : s.kind === "final" ? `translate(${w / 2 - 25},20)` : `translate(${w - 6},-6)`}><title>${liveTooltip(st)}</title>
            <rect x=${-badgeW(st)} y="-10" width=${badgeW(st)} height="20" rx="10" />
            <text x=${-badgeW(st) / 2} y="5" text-anchor="middle">${badgeText(st)}</text></g>`}
          ${!ro && s.kind !== "final" && html`<circle class="handle" cx=${w / 2} cy=${h} r="7" title=${t("glisser vers une étape pour créer une transition")}
            onMouseDown=${(ev) => { ev.stopPropagation(); setSelected(key); setEdgeSel(null);
              setLink({ src: s.id, prefix, from: { x: org.x + p.x + w / 2, y: org.y + p.y + h }, to: toPoint(ev) }); }} />`}
          </g>`; })}
      ${!ro && edges.map((e, i) => { const p = paths[i];
        return html`<g key=${"grip" + e.src + ">" + e.label} class=${"grip" + (isSel(e) ? " sel" : "")}
          onMouseDown=${(ev) => { pickEdge(e)(ev); setRt({ prefix, src: e.src, label: e.label, dst: e.dst, from: { x: org.x + p.ex, y: org.y + p.ey }, to: toPoint(ev) }); }}>
          <title>${t("Glisser vers une autre étape pour changer la cible")}</title>
          <circle class="griphit" cx=${p.ex} cy=${p.ey} r=${10 * px} /><circle class="gripdot" cx=${p.ex} cy=${p.ey} r=${5 * px} /></g>`; })}
    </g>`;
  };

  return html`<div class="graph">
    <div class="row">
      ${ro ? html`<span class="legend"><i class="st-running"></i>${STEP_STATUS_TEXT.running} <i class="st-done"></i>${STEP_STATUS_TEXT.done} <i class="st-failed"></i>${STEP_STATUS_TEXT.failed} <i class="st-idle"></i>${STEP_STATUS_TEXT.idle}</span>`
      : html`<select style=${{ width: 110 }} value=${kind} onChange=${(e) => setKind(e.target.value)}>
        ${kinds.map((k) => html`<option key=${k}>${k}</option>`)}</select>
      <button onClick=${addStep} title=${t("Ajoute dans la box sélectionnée, sinon au niveau de la sélection")}>${t("+ Étape")}</button>
      <button disabled=${!selected} onClick=${() => { const { prefix, id } = splitKey(selected); run({ op: "remove_step", step: id }, pathOf(prefix)).then(() => setSelected(null)); }}>${t("Supprimer")}</button>`}
      <button class="primary" onClick=${doArrange}>Arrange</button>
      <button title=${t("Ajuster")} onClick=${() => fit()}>⤢</button><button onClick=${() => { const v = view; zoom(0.8, v.x + v.w / 2, v.y + v.h / 2); }}>+</button><button onClick=${() => { const v = view; zoom(1.25, v.x + v.w / 2, v.y + v.h / 2); }}>−</button>
      <span class="grow"></span>
      ${actions}
      ${!ro && html`<button onClick=${() => setMode(mode === "graph" ? "scxml" : "graph")}>${mode === "graph" ? "SCXML" : t("Graphe")}</button>`}
    </div>
    ${mode === "scxml" ? html`<pre>${state.scxml}</pre>` : html`
    <svg ref=${svg} class=${rt ? "retarget" : ""} viewBox=${`${view.x} ${view.y} ${view.w} ${view.h}`} preserveAspectRatio="xMinYMin meet" onMouseMove=${onMove} onMouseUp=${onUp} onMouseLeave=${onUp}
         onMouseDown=${(e) => { if (e.target === svg.current) { setSelected(null); setEdgeSel(null); pan.current = { x: e.clientX, y: e.clientY, view }; } }}>
      <defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
        <path d="M0,0 L10,5 L0,10 z" fill="#5b6574" /></marker></defs>
      ${renderLevel(wf, "", { x: 0, y: 0 })}
      ${ghost && ghost.target.rect && html`<rect class="drop" x=${ghost.target.rect.x} y=${ghost.target.rect.y} width=${ghost.target.rect.w} height=${ghost.target.rect.h} />`}
      ${ghost && html`<rect class="ghostbox" x=${ghost.x} y=${ghost.y} width=${ghost.w} height=${ghost.h} />`}
      ${rt && html`<line class="ghost" x1=${rt.from.x} y1=${rt.from.y} x2=${rt.to.x} y2=${rt.to.y} />`}
      ${link && html`<line class="ghost" x1=${link.from.x} y1=${link.from.y} x2=${link.to.x} y2=${link.to.y} />`}
    </svg>`}
  </div>`;
}

// Partial reference being typed before the caret: after an unclosed `{{` in a prompt
// ("template"), or the identifier under the caret in a condition ("expr").
const refToken = (text, caret, mode) => {
  const before = text.slice(0, caret);
  if (mode === "template") {
    const open = before.lastIndexOf("{{");
    if (open < 0 || before.indexOf("}}", open) >= 0) return null;
    const part = before.slice(open + 2);
    const m = /^\s*([\w.-]*)$/.exec(part);
    return m ? { start: caret - m[1].length, word: m[1] } : null;
  }
  const m = /[A-Za-z_][\w.-]*$/.exec(before);
  return m ? { start: caret - m[0].length, word: m[0] } : { start: caret, word: "" };
};

const matchRefs = (refs, word) => {
  const w = word.toLowerCase();
  const head = refs.filter((r) => r.ref.toLowerCase().startsWith(w));
  const rest = w ? refs.filter((r) => !head.includes(r) && r.ref.toLowerCase().includes(w)) : [];
  return [...head, ...rest];
};

// How a field using references is read: a template is text where `{{ref}}` is replaced, an
// expression is evaluated as a whole (references without braces, gives a value, not text).
const REF_MODES = {
  template: { badge: t("texte {{ }}"), title: t("Texte : seules les variables entre {{ }} sont remplacées, le reste est gardé tel quel.") },
  expr: { badge: "ƒx expression", title: t("Expression évaluée : tout le champ est calculé (références sans {{ }}, comparaisons, and/or/not, len()).") },
};

// Text field; with `refs` ([{ref, info}]) it suggests references to step outputs
// (`{{` in a prompt, any identifier in a condition, Ctrl+Space to force).
function Field({ label, value, kind, onCommit, placeholder, refs, refMode = "template", hint = true, preview = false }) {
  const asText = kind === "json" ? JSON.stringify(value ?? null, null, 2) : value ?? "";
  const [v, setV] = useState(asText);
  const [menu, setMenu] = useState(null);
  const [previewing, setPreviewing] = useState(false);
  const el = useRef();
  const caret = useRef(null);
  useEffect(() => setV(asText), [asText]);
  useEffect(() => { if (caret.current != null && el.current) { el.current.setSelectionRange(caret.current, caret.current); caret.current = null; } }, [v]);
  const isEdited = useRef(false);  // typed in since the last save
  const edit = (text) => { isEdited.current = true; setV(text); };
  const commit = () => {
    setMenu(null);
    isEdited.current = false;
    if (v === asText) return;
    if (kind === "json") { try { onCommit(JSON.parse(v)); } catch { onCommit(undefined, t("JSON invalide")); } }
    else onCommit(v);
  };
  const suggest = (text, pos, force) => {
    if (!refs?.length) return;
    const t = refToken(text, pos, refMode);
    if (!t || (refMode === "expr" && !t.word && !force)) return setMenu(null);
    const items = matchRefs(refs, t.word).slice(0, 12);
    setMenu(items.length ? { ...t, items, i: 0 } : null);
  };
  const pick = (r) => {
    const end = menu.start + menu.word.length;
    let after = v.slice(end);
    const tail = /^[\w.-]*/.exec(after)[0]; after = after.slice(tail.length);
    let ins = r.ref;
    if (refMode === "template" && !/^\s*\??\s*\}\}/.test(after)) ins += "}}";
    caret.current = menu.start + ins.length;
    edit(v.slice(0, menu.start) + ins + after); setMenu(null);
  };
  const onKey = (e) => {
    if (menu) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); const n = menu.items.length;
        setMenu({ ...menu, i: (menu.i + (e.key === "ArrowDown" ? 1 : n - 1)) % n }); return; }
      if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); pick(menu.items[menu.i]); return; }
      if (e.key === "Escape") { e.preventDefault(); setMenu(null); return; }
    }
    if (e.key === " " && e.ctrlKey && refs?.length) { e.preventDefault(); suggest(v, e.target.selectionStart, true); return; }
    if (kind) { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); commit(); } }
    else if (e.key === "Enter") { e.preventDefault(); commit(); } else if (e.key === "Escape") { isEdited.current = false; setV(asText); }
  };
  const onInput = (e) => { edit(e.target.value); suggest(e.target.value, e.target.selectionStart); };
  useSaveOnUnmount(() => { if (isEdited.current) commit(); });
  const common = { ref: el, value: v, onInput, onBlur: commit, onKeyDown: onKey,
    onClick: (e) => menu && suggest(v, e.target.selectionStart) };
  const mode = refs ? REF_MODES[refMode] : null;
  return html`<div class=${"field" + (mode ? " " + refMode : "")}><label>${label}
      ${mode && html` <span class=${"mode " + refMode} title=${mode.title}>${mode.badge}</span>`}
      ${preview && html`<${PreviewToggle} previewing=${previewing} setPreviewing=${setPreviewing} />`}</label>
    ${previewing ? html`<${MarkdownPreview} text=${v} onEdit=${() => setPreviewing(false)} />`
      : kind ? html`<textarea rows=${kind === "json" ? 4 : 5} ...${common} />`
      : html`<input placeholder=${placeholder || ""} ...${common} />`}
    ${menu && html`<div class="refmenu">${menu.items.map((r, i) => html`
      <div key=${r.ref} class=${"refitem" + (i === menu.i ? " on" : "")}
        onMouseDown=${(e) => { e.preventDefault(); pick(r); }} onMouseEnter=${() => setMenu({ ...menu, i })}>
        <span>${r.ref}</span><span class="info">${referenceInfo(r.info)}</span></div>`)}</div>`}
    ${refs && hint && refMode === "template" ? html`<div class="hint">${t("Texte : les variables s'écrivent")} <code>{{plan}}</code> ${t("(tape")} <code>{{</code> ${t("ou Ctrl+Espace).")}</div>` : null}
    ${refs && hint && refMode === "expr" ? html`<div class="hint">${t("Expression évaluée : variables sans")} <code>{{ }}</code>${t(", ex.")} <code>review.score >= 7 and not review.blockers</code> ${t("(Ctrl+Espace).")}</div>` : null}
  </div>`;
}

// A prompt is written in Markdown: "Aperçu" shows it rendered, "Éditer" goes back to the text.
function PreviewToggle({ previewing, setPreviewing }) {
  return html`<span class="preview-toggle">
    <button class=${previewing ? "" : "on"} onClick=${() => setPreviewing(false)}>${t("Éditer")}</button>
    <button class=${previewing ? "on" : ""} onClick=${() => setPreviewing(true)}>${t("Aperçu")}</button></span>`;
}

// The rendered prompt; a double click goes back to editing it.
function MarkdownPreview({ text, onEdit }) {
  return html`<div class="preview" title=${t("Double-clic pour éditer")} onDoubleClick=${onEdit}>
    ${text.trim() ? html`<${Markdown} text=${text} />` : html`<span class="empty">${t("(vide)")}</span>`}</div>`;
}

// Language of a script step, among those the executor can run (`/api/meta`'s
// `script_languages`). A name it does not know stays shown, marked unknown.
function ScriptLanguageSelect({ value, languages, onCommit }) {
  const current = value || "python";
  return html`<div class="field"><label>language</label>
    <select value=${current} onChange=${(e) => onCommit(e.target.value)}>
      ${!languages.includes(current) && html`<option value=${current}>${current}${languages.length ? ` (${t("inconnu")})` : ""}</option>`}
      ${languages.map((name) => html`<option key=${name} value=${name}>${name}</option>`)}</select></div>`;
}

// Visual editor for a JSON schema describing an object: one row per property (name, kind,
// required, description), nested for objects, arrays and compositions. A kind is a type or a
// composition (allOf/oneOf/anyOf: a list of variants, not: one schema); an object can also hold
// composition groups next to its properties ("+ oneOf", ...). Keywords it does not show (enum,
// ...) are kept as they are; a schema of unknown kind is edited as JSON; the "JSON" toggle
// edits the raw schema.
const TYPES = ["string", "number", "integer", "boolean", "array", "object"];
const GROUPS = ["allOf", "oneOf", "anyOf"], COMBINATORS = [...GROUPS, "not"];
const GROUP_HINT = { allOf: t("toutes les variantes"), oneOf: t("exactement une variante"),
  anyOf: t("au moins une variante"), not: t("ne doit pas valider") };
const SHAPE = ["type", "items", "properties", "required", ...COMBINATORS];
const strip = (schema, keys) => Object.fromEntries(Object.entries(schema).filter(([k]) => !keys.includes(k)));
const kindOf = (schema) => {
  if (TYPES.includes(schema.type)) return schema.type;
  const present = COMBINATORS.filter((c) => c in schema);
  return !("type" in schema) && present.length === 1 ? present[0] : "";
};
const retype = (schema, kind) => {
  const rest = strip(schema, SHAPE);
  if (COMBINATORS.includes(kind)) {  // the current schema, if typed, becomes the first variant
    const { description: _d, ...first } = schema, sub = kindOf(schema) ? first : { type: "string" };
    return { ...rest, [kind]: kind === "not" ? sub : [sub] };
  }
  return { ...rest, type: kind, ...(kind === "array" ? { items: { type: "string" } } : kind === "object" ? { properties: {} } : {}) };
};

function KindSelect({ schema, onChange }) {
  const kind = kindOf(schema);
  return html`<select value=${kind} onChange=${(e) => onChange(retype(schema, e.target.value))}>
    ${!kind && html`<option value="">${t("autre")}</option>`}
    ${TYPES.map((t) => html`<option key=${t}>${t}</option>`)}
    <optgroup label="composition">${COMBINATORS.map((c) => html`<option key=${c}>${c}</option>`)}</optgroup></select>`;
}

// Kind of a schema, plus the kind of its items for an array.
function KindControls({ schema, onChange }) {
  const isArray = schema.type === "array";
  return html`<${KindSelect} schema=${schema} onChange=${onChange} />
    ${isArray && html`<span class="of">${t("de")}</span>`}
    ${isArray && html`<${KindSelect} schema=${schema.items || {}} onChange=${(s) => onChange({ ...schema, items: s })} />`}`;
}

// What goes under a schema's row: properties, variants, an array's items, or raw JSON.
function SchemaBody({ schema, onChange, outer = [] }) {
  const kind = kindOf(schema);
  if (kind === "object") return html`<${SchemaProps} schema=${schema} onChange=${onChange} outer=${outer} />`;
  if (COMBINATORS.includes(kind)) return html`<div class="schema"><${Compositions} schema=${schema} onChange=${onChange} outer=${outer} /></div>`;
  if (kind === "array") {
    const items = schema.items || {}, k = kindOf(items);
    return k === "object" || COMBINATORS.includes(k) || !k
      ? html`<${SchemaBody} schema=${items} onChange=${(s) => onChange({ ...schema, items: s })} />` : null;
  }
  if (kind) return null;
  return html`<div class="schema"><${Field} label="" kind="json" value=${schema}
    onCommit=${(v) => { if (v && typeof v === "object" && !Array.isArray(v)) onChange(v); }} /></div>`;
}

// The allOf/oneOf/anyOf/not groups of a schema, one box each. `outer`: the fields of the object
// holding the groups, which a variant can require ("exactly one of a, b").
function Compositions({ schema, onChange, outer = [] }) {
  const drop = (key) => onChange(strip(schema, [key]));
  return COMBINATORS.filter((c) => c in schema).map((c) => {
    const close = html`<button title=${t("supprimer le groupe {group}", { group: c })} onClick=${() => drop(c)}>×</button>`;
    if (c === "not") {
      const sub = schema.not && typeof schema.not === "object" ? schema.not : {};
      const set = (s) => onChange({ ...schema, not: s });
      return html`<div key=${c} class="schgroup">
        <div class="schrow"><b>not</b><span class="of">${GROUP_HINT.not}</span><${KindControls} schema=${sub} onChange=${set} />${close}</div>
        <${SchemaBody} schema=${sub} onChange=${set} outer=${outer} /></div>`;
    }
    const variants = Array.isArray(schema[c]) ? schema[c] : [];
    const set = (list) => onChange(list.length ? { ...schema, [c]: list } : strip(schema, [c]));
    const update = (i, s) => set(variants.map((v, j) => (j === i ? s : v)));
    return html`<div key=${c} class="schgroup">
      <div class="schrow"><b>${c}</b><span class="of">${GROUP_HINT[c]}</span>${close}</div>
      ${variants.map((v, i) => html`<div key=${i} class="schfield">
        <div class="schrow"><span class="of">#${i + 1}</span>
          <${KindControls} schema=${v} onChange=${(s) => update(i, s)} />
          <button title=${t("supprimer la variante")} onClick=${() => set(variants.filter((_, j) => j !== i))}>×</button></div>
        <${SchemaBody} schema=${v} onChange=${(s) => update(i, s)} outer=${outer} /></div>`)}
      <button onClick=${() => set([...variants, { type: "object", properties: {} }])}>${t("+ Variante")}</button>
    </div>`; });
}

function SchemaProps({ schema, onChange, outer = [] }) {
  const props = schema.properties || {}, req = schema.required || [];
  const set = (properties, required) => { const { required: _r, ...rest } = schema;
    onChange({ ...rest, properties, ...(required.length ? { required } : {}) }); };
  const update = (name, sub) => set({ ...props, [name]: sub }, req);
  const rename = (name, to) => { to = to.trim(); if (!to || to === name || to in props) return;
    set(Object.fromEntries(Object.entries(props).map(([k, v]) => [k === name ? to : k, v])), req.map((r) => (r === name ? to : r))); };
  const remove = (name) => { const { [name]: _, ...others } = props; set(others, req.filter((r) => r !== name)); };
  const add = () => { let i = 1; while (`field${i}` in props) i++;
    set({ ...props, [`field${i}`]: { type: "string" } }, [...req, `field${i}`]); };
  const addGroup = (c) => { const blank = { type: "object", properties: {} }; onChange({ ...schema, [c]: c === "not" ? blank : [blank] }); };
  return html`<div class="schema">
    ${Object.entries(props).map(([name, sub]) => {
      const describe = (v) => { const { description: _d, ...rest } = sub; update(name, v.trim() ? { ...rest, description: v.trim() } : rest); };
      return html`<div key=${name} class="schfield">
        <div class="schrow">
          <${Field} label="" value=${name} placeholder=${t("nom")} onCommit=${(v) => rename(name, v)} />
          <${KindControls} schema=${sub} onChange=${(s) => update(name, s)} />
          <label class="req" title=${t("champ obligatoire")}><input type="checkbox" checked=${req.includes(name)}
            onChange=${(e) => set(props, e.target.checked ? [...req, name] : req.filter((r) => r !== name))} /> ${t("requis")}</label>
          <button title=${t("supprimer le champ")} onClick=${() => remove(name)}>×</button>
        </div>
        <${Field} label="" value=${sub.description || ""} placeholder=${t("description (optionnelle)")} onCommit=${describe} />
        <${SchemaBody} schema=${sub} onChange=${(s) => update(name, s)} />
      </div>`; })}
    ${outer.length || req.some((r) => !(r in props)) ? html`<div class="schrow schouter"><span class="of">${t("exige aussi")}</span>
      ${req.filter((r) => !(r in props)).map((r) => html`<span key=${r} class="chip">${r}
        <button title=${t("ne plus exiger ce champ")} onClick=${() => set(props, req.filter((x) => x !== r))}>×</button></span>`)}
      ${outer.some((o) => !req.includes(o) && !(o in props)) && html`<select value="" title=${t("exiger un champ de l'objet englobant")}
        onChange=${(e) => e.target.value && set(props, [...req, e.target.value])}><option value="">${t("+ champ…")}</option>
        ${outer.filter((o) => !req.includes(o) && !(o in props)).map((o) => html`<option key=${o}>${o}</option>`)}</select>`}</div>` : null}
    <${Compositions} schema=${schema} onChange=${onChange} outer=${Object.keys(props)} />
    <div class="schadd"><button onClick=${add}>${t("+ Champ")}</button>
      ${COMBINATORS.filter((c) => !(c in schema)).map((c) => html`<button key=${c} title=${GROUP_HINT[c]} onClick=${() => addGroup(c)}>+ ${c}</button>`)}</div>
  </div>`;
}

function SchemaEditor({ label, value, onCommit }) {
  const [raw, setRaw] = useState(false);
  const visual = value == null || value.type === "object";
  return html`<div>
    <div class="schhead"><label>${label}</label>
      <button disabled=${!visual} title=${visual ? "" : t("Ce schéma n'est pas un objet : édition en JSON uniquement")}
        onClick=${() => setRaw(!raw)}>${raw || !visual ? t("Visuel") : "JSON"}</button></div>
    ${raw || !visual ? html`<${Field} label="" kind="json" value=${value} onCommit=${onCommit} />`
      : html`<${SchemaProps} schema=${value || { type: "object", properties: {} }}
          onChange=${(s) => onCommit(Object.keys(s.properties).length || COMBINATORS.some((c) => c in s) ? s : null)} />`}
  </div>`;
}

function EdgeSettings({ wf, edge, run, setEdgeSel }) {
  const target = wf.transitions[edge.src]?.[edge.label];
  if (target === undefined) return null;
  const rename = (label) => { label = label.trim(); if (!label || label === edge.label) return;
    run({ ops: [{ op: "add_transition", step: edge.src, label, target }, { op: "remove_transition", step: edge.src, label: edge.label }] })
      .then(() => setEdgeSel({ src: edge.src, label })); };
  return html`<div class="settings"><h3 style=${{ margin: 0 }}>Transition</h3>
    <div><label>${t("depuis")}</label><input value=${edge.src} disabled /></div>
    <${Field} label="label" value=${edge.label} onCommit=${rename} />
    <div><label>${t("vers")}</label><select value=${target}
      onChange=${(e) => run({ op: "retarget_transition", step: edge.src, label: edge.label, target: e.target.value })}>
      ${wf.steps.filter((s) => s.kind !== "initial").map((s) => html`<option key=${s.id}>${s.id}</option>`)}</select></div>
    <button onClick=${() => run({ op: "remove_transition", step: edge.src, label: edge.label }).then(() => setEdgeSel(null))}>${t("Supprimer la transition")}</button>
  </div>`;
}

// Permission flags (`client_options.flags`): harness-independent names, mapped by each client
// to its own args (sent by `/api/meta`). Without any, `-p` refuses every write.
const FLAG_HELP = {
  "auto-edit": t("Modifier les fichiers sans demander"),
  "cursor:auto-edit": t("Modifier les fichiers et lancer des commandes shell sans demander"),
};

function Permissions({ step, clients, onCommit }) {
  const opts = step.client_options || {};
  const flags = Array.isArray(opts.flags) ? opts.flags : [];
  const info = clients.find((c) => c.name === (step.client || "claude"));
  const known = info?.flags || {};
  const names = [...new Set([...Object.keys(known), ...flags])];
  const toggle = (f, on) => {
    const next = on ? [...flags, f] : flags.filter((x) => x !== f);
    const { flags: _, ...rest } = opts;
    onCommit(next.length ? { ...rest, flags: next } : rest);
  };
  return html`<div class="perms"><label>permissions</label>
    ${!names.length && html`<div class="hint">${info ? t("Le client {name} n'a pas de permission réglable.", { name: info.name }) : t("Client inconnu.")}</div>`}
    ${names.map((f) => html`<label key=${f} class="perm">
      <input type="checkbox" checked=${flags.includes(f)} onChange=${(e) => toggle(f, e.target.checked)} />
      <span><b>${f}</b> ${FLAG_HELP[`${info?.name}:${f}`] || FLAG_HELP[f] || ""}
        ${known[f] ? html` <code>${known[f].join(" ")}</code>` : html` <span class="bad">${t("non supporté par ce client")}</span>`}</span>
    </label>`)}
    ${names.length > 0 && !flags.length && html`<div class="hint">${t("Sans permission, l'agent ne peut écrire aucun fichier.")}</div>`}
  </div>`;
}

// Fields holding a template (`{{ref}}`) or an expression over references.
const REF_FIELDS = { prompt: "template", system_prompt: "template", items: "expr" };
// Fields written in Markdown, which can be previewed rendered.
const MARKDOWN_FIELDS = ["prompt", "system_prompt"];

// Where a parallel_for_each step's sub-workflow is: inline (drawn inside the step, edited in
// the graph) or in a JSON file (`path`).
function SubWorkflow({ step, onCommit }) {
  const inline = hasInner(step);
  return html`<div class="field"><label>${t("sous-workflow")}</label>
    <select value=${inline ? "inline" : "file"}
      onChange=${(e) => onCommit(e.target.value === "inline" ? { workflow: emptyWorkflow(), path: "" } : { workflow: null, path: "sub.json" })}>
      <option value="inline">${t("inline (dessiné dans l'étape)")}</option>
      <option value="file">${t("fichier JSON (path)")}</option></select>
    ${!inline && html`<${Field} key=${step.id + "path"} label="path" value=${step.path} onCommit=${(v) => onCommit({ path: v })} />`}
    <div class="hint">${t("Chaque passage reçoit un élément de la liste comme entrée : un objet tel quel (")}<code>{{input.title}}</code>${t("), sinon")} <code>{{input}}</code>${t("; sortie :")} <code>{"results": [...]}</code> ${t("dans l'ordre de la liste.")}</div>
  </div>`;
}

// Where the runs of a parallel_for_each work (`worktree`, `steps/foreach.py`): all in the
// workflow's directory, each in a new git worktree ("new"), or in a pool of worktrees named by
// folder or branch (the user's own, already set up; a name naming none is created).
const NEW_WORKTREES = "new";
const worktreeNames = (text) => text.split(",").map((name) => name.trim()).filter(Boolean);
function WorktreeSetting({ step, onCommit }) {
  const mode = step.worktree == null ? "none" : step.worktree === NEW_WORKTREES ? "new" : "pool";
  const pickMode = (newMode) => onCommit(newMode === "none" ? null : newMode === "new" ? NEW_WORKTREES : ["../" + t("mon-worktree")]);
  return html`<div class="field"><label>worktree</label>
    <select value=${mode} onChange=${(e) => pickMode(e.target.value)}>
      <option value="none">${t("aucun : tous dans le dossier du workflow")}</option>
      <option value="new">${t("un nouveau worktree git par passage")}</option>
      <option value="pool">${t("des worktrees existants (un par passage en cours)")}</option></select>
    ${mode === "pool" && html`<${Field} key=${step.id + "worktrees"} label="" value=${step.worktree.join(", ")}
      placeholder=${t("dossiers ou branches, séparés par des virgules")}
      onCommit=${(v) => { const names = worktreeNames(v); if (names.length) onCommit(names); }} />`}
    <div class="hint">${mode === "new" ? t("Chaque passage travaille sur sa propre branche, gardée ensuite ; sortie : aussi")
      : mode === "pool" ? t("Un worktree n'est utilisé que par un passage à la fois ; sortie : aussi")
      : t("Les agents des passages parallèles modifient alors les mêmes fichiers.")}${mode !== "none" && html` <code>{"worktrees": [{path, branch}]}</code>`}</div>
  </div>`;
}

// Client of an agentic step, picked among the registered clients. A name the designer does
// not know (a plugin not loaded here) stays selectable, marked unknown.
function ClientSelect({ value, clients, onCommit }) {
  const current = value || "claude";
  const names = clients.map((c) => c.name);
  return html`<div class="field"><label>client</label>
    <select value=${current} onChange=${(e) => onCommit(e.target.value)}>
      ${!names.includes(current) && html`<option value=${current}>${current}${names.length ? ` (${t("inconnu")})` : ""}</option>`}
      ${names.map((n) => html`<option key=${n} value=${n}>${n}</option>`)}</select></div>`;
}

function Settings({ state, selected, setSelected, run, setError, kinds, edgeSel, setEdgeSel, refKey, clients = [], scriptLanguages = [] }) {
  const wf = state.workflow;
  if (edgeSel) return html`<${EdgeSettings} wf=${wf} edge=${edgeSel} run=${run} setEdgeSel=${setEdgeSel} />`;
  const step = wf.steps.find((s) => s.id === selected);
  const [newLabel, setNewLabel] = useState("");
  if (!step) return html`<div class="settings"><h3 style=${{ margin: 0 }}>Workflow</h3>
    <${Field} label="name" value=${wf.name} onCommit=${(v) => run({ op: "set_properties", name: v })} />
    <${Field} label="max_steps" value=${String(wf.max_steps)} onCommit=${(v) => run({ op: "set_properties", max_steps: v })} />
    <div style=${{ color: "var(--dim)" }}>${t("Sélectionne une étape pour éditer ses paramètres.")}</div></div>`;
  const wiring = wf.transitions[step.id] || {};
  const refs = state.references?.[refKey] || { prompt: [], condition: [] };
  const ids = wf.steps.map((s) => s.id);
  return html`<div class="settings">
    <${Field} key=${"id" + step.id} label="id" value=${step.id}
      onCommit=${(v) => { v = v.trim(); if (v) run({ op: "rename_step", step: step.id, new_id: v }).then(() => setSelected(v)); }} />
    <div><label>kind</label><select value=${step.kind}
      onChange=${(e) => run({ op: "change_step_kind", step: step.id, kind: e.target.value, fields: defaults(e.target.value) })}>
      ${kinds.map((k) => html`<option key=${k}>${k}</option>`)}</select></div>
    ${(FIELDS[step.kind] || []).map(([f, fieldType]) => fieldType === "permissions"
      ? html`<${Permissions} key=${step.id + f} step=${step} clients=${clients}
          onCommit=${(v) => run({ op: "update_step", step: step.id, fields: { client_options: v } })} />`
      : fieldType === "client" ? html`<${ClientSelect} key=${step.id + f} value=${step.client} clients=${clients}
          onCommit=${(v) => run({ op: "update_step", step: step.id, fields: { client: v } })} />`
      : fieldType === "language" ? html`<${ScriptLanguageSelect} key=${step.id + f} value=${step.language} languages=${scriptLanguages}
          onCommit=${(v) => run({ op: "update_step", step: step.id, fields: { language: v } })} />`
      : fieldType === "code" ? html`<${ScriptEditor} key=${step.id + f} label=${f} value=${step[f]} language=${step.language}
          onCommit=${(v) => run({ op: "update_step", step: step.id, fields: { [f]: v } })} />`
      : fieldType === "subworkflow" ? html`<${SubWorkflow} key=${step.id + f} step=${step}
          onCommit=${(fields) => run({ op: "update_step", step: step.id, fields })} />`
      : fieldType === "worktree" ? html`<${WorktreeSetting} key=${step.id + f} step=${step}
          onCommit=${(v) => run({ op: "update_step", step: step.id, fields: { worktree: v } })} />`
      : fieldType === "int" ? html`<${Field} key=${step.id + f} label=${f} value=${step[f] == null ? "" : String(step[f])} placeholder="4"
          onCommit=${(v) => { const n = v.trim() === "" ? 4 : Number(v); Number.isInteger(n) && n >= 1 ? run({ op: "update_step", step: step.id, fields: { [f]: n } }) : setError(t("{field} : entier >= 1 attendu", { field: f })); }} />`
      : html`<${fieldType === "schema" ? SchemaEditor : Field} key=${step.id + f} label=${f} kind=${fieldType} value=${step[f]}
      refs=${REF_FIELDS[f] && (REF_FIELDS[f] === "expr" ? refs.condition : refs.prompt)} refMode=${REF_FIELDS[f]}
      preview=${MARKDOWN_FIELDS.includes(f)}
      onCommit=${(v, err) => err ? setError(err) : run({ op: "update_step", step: step.id, fields: { [f]: v } })} />`)}
    ${step.kind !== "final" && html`<div class="trlist"><label>transitions</label>
      ${Object.entries(wiring).map(([label, target]) => html`<div class="trrow trcard" key=${label}>
        <${Field} key=${label} label="" value=${label} onCommit=${(v) => { v = v.trim(); if (v) run({ ops: [{ op: "add_transition", step: step.id, label: v, target }, { op: "remove_transition", step: step.id, label }] }); }} /><select value=${target}
          onChange=${(e) => run({ op: "retarget_transition", step: step.id, label, target: e.target.value })}>
          ${ids.filter((i) => i !== wf.steps.find((s) => s.kind === "initial")?.id).map((i) => html`<option key=${i}>${i}</option>`)}</select>
        <button onClick=${() => run({ op: "remove_transition", step: step.id, label })}>×</button>
        <div class="trcond"><${Field} key=${"cond" + step.id + label} label="condition" value=${(step.conditions || {})[label] || ""}
          placeholder=${t("condition, ex. {step}.score >= 7", { step: step.id })} refs=${refs.condition} refMode="expr" hint=${false}
          onCommit=${(v) => run({ op: "set_condition", step: step.id, label, condition: v })} /></div></div>`)}
      <form class="trrow trnew" onSubmit=${(e) => { e.preventDefault(); const t = ids.find((i) => i !== step.id && wf.steps.find((s) => s.id === i).kind !== "initial") || step.id;
        if (newLabel.trim()) run({ op: "add_transition", step: step.id, label: newLabel.trim(), target: t }).then(() => setNewLabel("")); }}>
        <input placeholder=${t("nouveau label")} value=${newLabel} onInput=${(e) => setNewLabel(e.target.value)} />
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
  const [chatClients, setChatClients] = useState([]);
  const [scriptLanguages, setScriptLanguages] = useState([]);
  const [arrangeKey, setArrangeKey] = useState(0);
  const [isLaunching, setIsLaunching] = useState(false);
  const [defaultDirectory, setDefaultDirectory] = useState("");
  const [folder, setFolder] = useState("");
  const [isOpeningFolder, setIsOpeningFolder] = useState(false);
  const closeOpenFolder = useCallback(() => setIsOpeningFolder(false), []);
  const closeLaunch = useCallback(() => setIsLaunching(false), []);
  const savePositions = (p) => api("PUT", `${workflowUrl(state.name)}/positions`, { positions: p }).catch(() => {});

  // Level the settings pane works on: the selected edge's, else the selected step's.
  const wf = state?.workflow;
  const selLevel = edgeSel ? edgeSel.prefix : selected ? splitKey(selected).prefix : "";
  const lvWf = wf && levelOf(wf, selLevel);
  useEffect(() => { if (wf && !lvWf) { setSelected(null); setEdgeSel(null); } }, [wf, lvWf]);

  // The workflow shown. An answer about another one is dropped: an edit saved while switching
  // workflows (the field lost the focus on that click) answers after the new workflow is shown.
  const shownName = useRef(null);
  const apply = useCallback((s) => {
    if (s.name !== shownName.current) return;
    setState(s);
    setPositions((old) => fillMissing(s.workflow, { ...s.positions, ...old }));
  }, []);
  const showList = (r) => { setNames(r.workflows); setFolder(r.folder); rememberFolder(r.folder); };
  const refresh = () => api("GET", "/workflows").then(showList);
  // Another folder of workflows: the workflow shown belonged to the previous one.
  const openFolder = async (path) => {
    const r = await api("POST", "/folder", { path });
    shownName.current = null;
    setState(null); setSelected(null); setEdgeSel(null); setPositions({}); setError("");
    showList(r);
  };
  useEffect(() => { refresh(); api("GET", "/meta").then((m) => { setKinds(m.steps); setChatClients(m.chat_clients || []); setScriptLanguages(m.script_languages || []); setDefaultDirectory(m.directory || ""); }); }, []);

  const show = (s) => { shownName.current = s.name; apply(s); };
  const select = async (n) => {
    shownName.current = n;
    setError(""); setSelected(null); setEdgeSel(null); setPositions({});
    try { apply(await api("GET", workflowUrl(n))); } catch (e) { setError(e.message); }
  };
  const create = async (name) => { try { const s = await api("POST", "/workflows", { name }); setPositions({}); show(s); refresh(); } catch (e) { setError(e.message); } };
  const del = async (n) => { if (!confirm(t("Supprimer {name} ?", { name: n }))) return;
    await api("DELETE", workflowUrl(n)); if (state?.name === n) { shownName.current = null; setState(null); } refresh(); };
  const run = async (op, path = []) => { setError(""); try { const s = await api("POST", `${workflowUrl(state.name)}/ops`, { ...op, path }); apply(s); refresh(); }
    catch (e) { setError(e.message); throw e; } };
  const onChat = (s, edited) => { apply(s); refresh(); if (edited) setArrangeKey((k) => k + 1); };
  const quiet = (op, path) => run(op, path).catch(() => {});

  const selId = selected && !edgeSel ? splitKey(selected).id : null;
  return html`<div class="app">
    <${WorkflowList} names=${names} current=${state?.name} onSelect=${select} onCreate=${create} onDelete=${del}
      folder=${folder} onOpenFolder=${() => setIsOpeningFolder(true)} />
    <div class="pane" style=${{ minHeight: 0 }}>
      <${Chat} state=${state} onUpdate=${onChat} setError=${setError} clients=${chatClients} />
      ${error && html`<div class="err">${error}</div>`}
    </div>
    <div class="pane right">
      ${state ? html`
        <${Graph} state=${state} positions=${positions} setPositions=${setPositions} savePositions=${savePositions} selected=${selected}
          setSelected=${setSelected} edgeSel=${edgeSel} setEdgeSel=${setEdgeSel} run=${quiet} kinds=${kinds} arrangeKey=${arrangeKey}
          actions=${html`<button class="primary" onClick=${() => setIsLaunching(true)} title=${t("Lancer ce workflow et suivre son exécution")}>${t("▶ Exécuter")}</button>`} />
        ${lvWf && html`<${Settings} key=${state.name} state=${{ ...state, workflow: lvWf }} selected=${selId}
          setSelected=${(id) => setSelected(id == null ? null : selLevel + id)}
          run=${(op) => quiet(op, pathOf(selLevel))} setError=${setError} kinds=${kinds}
          edgeSel=${edgeSel} setEdgeSel=${(e) => setEdgeSel(e && { ...e, prefix: selLevel })} refKey=${selId && selLevel + selId} clients=${chatClients} scriptLanguages=${scriptLanguages} />`}`
      : html`<div class="settings">${t("Choisis ou crée un workflow.")}</div>`}
    </div>
    ${isLaunching && html`<${LaunchDialog} names=${names} current=${state?.name} clients=${chatClients}
      defaultDirectory=${defaultDirectory} onClose=${closeLaunch} />`}
    ${isOpeningFolder && html`<${OpenFolderDialog} folder=${folder} onOpen=${openFolder} onClose=${closeOpenFolder} />`}
  </div>`;
}

// `/?run=<id>`: the window following a run; otherwise the designer.
const runId = new URLSearchParams(location.search).get("run");
createRoot(document.getElementById("root")).render(runId ? html`<${RunView} id=${runId} />` : html`<${App} />`);
