// Running a workflow from the designer: the "Exécuter" dialog (workflow, input, client,
// working directory), and, in the window following the run, the panel answering the
// questions its scripts ask (`ask_user`, `ask_user_terminal` too: `ask_designer.py`).
import React, { useState, useEffect, useRef } from "react";
import htm from "htm";
import { t } from "./i18n.js";
import { api } from "./api.js";

const html = htm.bind(React.createElement);

export const RUN_WINDOW_FEATURES = "width=1300,height=820";
export const runWindowUrl = (id) => `/?run=${encodeURIComponent(id)}`;
export const openRunWindow = (id) => window.open(runWindowUrl(id), `run-${id}`, RUN_WINDOW_FEATURES);

// Kept in the browser: the input last used for each workflow, the client and the directory.
const LAUNCH_SETTINGS_KEY = "launchSettings";

function loadLaunchSettings() {
  try {
    return JSON.parse(localStorage.getItem(LAUNCH_SETTINGS_KEY)) || {};
  } catch {
    return {};
  }
}

function saveLaunchSettings({ workflow, input, client, directory }) {
  const settings = loadLaunchSettings();
  settings.inputs = { ...settings.inputs, [workflow]: input };
  settings.client = client;
  settings.directory = directory;
  localStorage.setItem(LAUNCH_SETTINGS_KEY, JSON.stringify(settings));
}

const savedInput = (workflow) => loadLaunchSettings().inputs?.[workflow] ?? "";

// The input is sent as typed: a JSON object, or any other text ({{input}} renders it).
function inputKind(input) {
  const text = input.trim();
  if (!text) return t("vide : l'entrée sera {}");
  try {
    const value = JSON.parse(text);
    if (value && typeof value === "object" && !Array.isArray(value)) return t("objet JSON");
  } catch {
    // Not JSON: plain text.
  }
  return t("texte : {{input}} le rendra tel quel");
}

// The folders of a folder of this computer, to pick the directory the run works in.
function DirectoryBrowser({ path, onPick }) {
  const [listing, setListing] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let isCurrent = true;
    api("GET", `/directories?path=${encodeURIComponent(path)}`)
      .then((answer) => { if (isCurrent) { setListing(answer); setError(""); } })
      .catch((failure) => { if (isCurrent) setError(failure.message); });
    return () => { isCurrent = false; };
  }, [path]);
  if (error) return html`<div class="folders"><div class="err">${error}</div></div>`;
  if (!listing) return html`<div class="folders"><div class="dim">${t("Chargement…")}</div></div>`;
  const hasParent = listing.parent !== listing.path;
  return html`<div class="folders">
    ${hasParent && html`<div class="folderitem" onClick=${() => onPick(listing.parent)}>↑ ..</div>`}
    ${listing.directories.map((folder) => html`<div key=${folder.path} class="folderitem" onClick=${() => onPick(folder.path)}>📁 ${folder.name}</div>`)}
    ${listing.directories.length === 0 && html`<div class="dim">${t("Aucun sous-dossier")}</div>`}
  </div>`;
}

// Dialog of the "Exécuter" button. The run window is opened at the click (a window opened
// after the server's answer would be blocked as a popup), then sent to the run.
export function LaunchDialog({ names, current, clients, defaultDirectory, onClose }) {
  const saved = loadLaunchSettings();
  const [workflow, setWorkflow] = useState(current || names[0] || "");
  const [input, setInput] = useState(savedInput(current));
  const [client, setClient] = useState(saved.client || "");
  const [directory, setDirectory] = useState(saved.directory || defaultDirectory || "");
  const [isBrowsing, setIsBrowsing] = useState(false);
  const [isStarting, setIsStarting] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    const closeOnEscape = (event) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [onClose]);

  const pickWorkflow = (name) => { setWorkflow(name); setInput(savedInput(name)); };
  const launch = async (event) => {
    event.preventDefault();
    const runWindow = window.open("", "_blank", RUN_WINDOW_FEATURES);
    if (runWindow) runWindow.document.body.textContent = t("Démarrage…");
    setIsStarting(true);
    setError("");
    try {
      const { id } = await api("POST", "/runs", { workflow, input, client, directory });
      saveLaunchSettings({ workflow, input, client, directory });
      if (runWindow) runWindow.location.href = runWindowUrl(id);
      else openRunWindow(id);
      onClose();
    } catch (failure) {
      runWindow?.close();
      setError(failure.message);
      setIsStarting(false);
    }
  };
  const stopClick = (event) => event.stopPropagation();
  return html`<div class="overlay" onClick=${onClose}>
    <form class="launchdialog" onClick=${stopClick} onSubmit=${launch}>
      <div class="row0"><h3>${t("Exécuter un workflow")}</h3><span class="grow"></span>
        <button type="button" onClick=${onClose} title=${t("fermer (Échap)")}>×</button></div>
      <label>${t("Workflow")}
        <select value=${workflow} onChange=${(event) => pickWorkflow(event.target.value)}>
          ${names.map((name) => html`<option key=${name} value=${name}>${name}</option>`)}</select></label>
      <label><span>${t("Entrée")} <span class="dim">· ${inputKind(input)}</span></span>
        <textarea rows="5" value=${input} placeholder=${t("{\"request\": \"...\"} ou du texte")}
          onInput=${(event) => setInput(event.target.value)} /></label>
      <label>${t("Client")}
        <select value=${client} onChange=${(event) => setClient(event.target.value)}>
          <option value="">${t("celui de chaque étape")}</option>
          ${clients.map((info) => html`<option key=${info.name} value=${info.name}>${t("{client} pour toutes les étapes", { client: info.name })}</option>`)}
        </select></label>
      <label><span>${t("Dossier de travail")} <span class="dim">· ${t("agents et scripts y travaillent")}</span></span>
        <div class="dirrow">
          <input value=${directory} onInput=${(event) => setDirectory(event.target.value)} spellcheck="false" />
          <button type="button" class=${isBrowsing ? "on" : ""} onClick=${() => setIsBrowsing(!isBrowsing)}>${t("Parcourir")}</button>
        </div></label>
      ${isBrowsing && html`<${DirectoryBrowser} path=${directory || defaultDirectory || "."} onPick=${setDirectory} />`}
      <div class="dim hint">${t("Les questions des scripts (ask_user) s'affichent dans la fenêtre de suivi du run.")}</div>
      ${error && html`<div class="err">${error}</div>`}
      <div class="row0"><span class="grow"></span>
        <button type="button" onClick=${onClose}>${t("Annuler")}</button>
        <button class="primary" disabled=${!workflow || isStarting}>${isStarting ? t("Démarrage…") : t("▶ Lancer")}</button></div>
    </form>
  </div>`;
}

const IMAGE_FILE = /\.(png|jpe?g|gif|bmp|webp|svg|ico)$/i;
const baseName = (path) => path.split(/[\\/]/).pop();

// A file of the computer of the browser, read to be sent with the answer: `{name, data}`,
// `data` in base64 (what `ask_browser.save_uploaded_files` saves), plus a preview address.
function readFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const dataUrl = String(reader.result);
      resolve({ name: file.name || "image.png", data: dataUrl.slice(dataUrl.indexOf(",") + 1),
        preview: file.type.startsWith("image/") ? dataUrl : null });
    };
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

// The oldest question waiting for an answer: its text, the files shown with it (images
// previewed), and the answer: text, pasted images, dropped or picked files.
export function QuestionPanel({ runId, questions, onAnswered }) {
  const question = questions[0];
  const [text, setText] = useState("");
  const [files, setFiles] = useState([]);
  const [isSending, setIsSending] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  const [error, setError] = useState("");
  const textarea = useRef();
  const picker = useRef();
  useEffect(() => {
    setText(""); setFiles([]); setError("");
    textarea.current?.focus();
  }, [question?.id]);
  if (!question) return null;

  const runPath = `/runs/${encodeURIComponent(runId)}`;
  const shownFileUrl = (index) => `/api${runPath}/questions/${question.id}/files/${index}`;
  const addFiles = async (fileList) => {
    try {
      const readFiles = await Promise.all([...fileList].map(readFile));
      setFiles((previous) => [...previous, ...readFiles]);
    } catch (failure) { setError(failure.message); }
  };
  const removeFile = (index) => setFiles((previous) => previous.filter((file, i) => i !== index));
  const send = async () => {
    setIsSending(true);
    try {
      await api("POST", `${runPath}/answer`, {
        question: question.id, text, files: files.map(({ name, data }) => ({ name, data })) });
      onAnswered(question.id);
    } catch (failure) { setError(failure.message); }
    setIsSending(false);
  };
  const onKeyDown = (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) { event.preventDefault(); send(); }
  };
  const onPaste = (event) => {
    const pastedFiles = [...event.clipboardData.files];
    if (pastedFiles.length) { event.preventDefault(); addFiles(pastedFiles); }
  };
  const onDragOver = (event) => { event.preventDefault(); setIsDragging(true); };
  const onDrop = (event) => { event.preventDefault(); setIsDragging(false); addFiles(event.dataTransfer.files); };

  return html`<div class=${"question" + (isDragging ? " dragging" : "")}
      onDragOver=${onDragOver} onDragLeave=${() => setIsDragging(false)} onDrop=${onDrop}>
    <div class="qhead">❓ ${t("Le workflow te pose une question")}
      ${questions.length > 1 && html`<span class="dim"> · ${t("{count} en attente", { count: questions.length })}</span>`}</div>
    <div class="qtext">${question.question}</div>
    ${question.files?.length > 0 && html`<div class="qfiles">${question.files.map((path, index) => html`
      <a key=${index} href=${shownFileUrl(index)} target="_blank" title=${path}>
        ${IMAGE_FILE.test(path) ? html`<img src=${shownFileUrl(index)} />` : html`📄 ${baseName(path)}`}</a>`)}</div>`}
    <textarea ref=${textarea} rows="4" value=${text} onInput=${(event) => setText(event.target.value)}
      onKeyDown=${onKeyDown} onPaste=${onPaste}
      placeholder=${t("Ta réponse… Ctrl/⌘+Entrée pour envoyer. Colle une capture ou dépose des fichiers ici.")} />
    ${files.length > 0 && html`<div class="attached">${files.map((file, index) => html`
      <span key=${index} class="chip" title=${file.name}>
        ${file.preview ? html`<img src=${file.preview} />` : "📄"} ${file.name}
        <span class="x" title=${t("retirer")} onClick=${() => removeFile(index)}>×</span></span>`)}</div>`}
    <div class="qactions">
      <button type="button" onClick=${() => picker.current.click()}>${t("📎 Joindre des fichiers")}</button>
      <input type="file" multiple hidden ref=${picker} onChange=${(event) => { addFiles(event.target.files); event.target.value = ""; }} />
      <span class="grow"></span>
      <button class="primary" disabled=${isSending} onClick=${send}>${t("Envoyer")}</button>
    </div>
    ${error && html`<div class="err">${error}</div>`}
  </div>`;
}
