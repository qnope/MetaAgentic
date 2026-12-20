// Running a workflow from the designer: the "Exécuter" dialog (workflow, client, working
// directory, git worktree; no input: a workflow asks what it needs with `ask_user`), and,
// in the window following the run, the panel answering the questions its scripts ask
// (`ask_user`, `ask_user_terminal` too: `ask_designer.py`).
import React, { useState, useEffect, useLayoutEffect, useRef } from "react";
import htm from "htm";
import { t } from "./i18n.js";
import { api } from "./api.js";
import { Markdown } from "./markdown.js";

const html = htm.bind(React.createElement);

export const RUN_WINDOW_FEATURES = "width=1300,height=820";
export const runWindowUrl = (id) => `/?run=${encodeURIComponent(id)}`;
export const openRunWindow = (id) => window.open(runWindowUrl(id), `run-${id}`, RUN_WINDOW_FEATURES);

// Kept in the browser: the client, the directory and the worktree.
const LAUNCH_SETTINGS_KEY = "launchSettings";

function loadLaunchSettings() {
  try {
    return JSON.parse(localStorage.getItem(LAUNCH_SETTINGS_KEY)) || {};
  } catch {
    return {};
  }
}

function saveLaunchSettings({ client, directory, worktreeChoice, newWorktree }) {
  const settings = loadLaunchSettings();
  delete settings.inputs; // Left by the versions that had an input field.
  settings.client = client;
  settings.directory = directory;
  settings.worktreeChoice = worktreeChoice;
  settings.newWorktree = newWorktree;
  localStorage.setItem(LAUNCH_SETTINGS_KEY, JSON.stringify(settings));
}

// The folders of a folder of this computer, to pick the directory the run works in.
export function DirectoryBrowser({ path, onPick }) {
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

const baseName = (path) => path.split(/[\\/]/).pop();

// Value of the worktree list asking for a new worktree (the others are worktree paths, "" for none).
const NEW_WORKTREE = "\u0000new";
// How long the dialog waits after the directory was typed before listing its worktrees.
const WORKTREE_LISTING_DELAY_MS = 300;

// The git worktrees of the repository of `directory` (`GET /api/worktrees`): `{worktrees, error}`.
function useWorktrees(directory) {
  const [listing, setListing] = useState({ worktrees: [], error: "" });
  useEffect(() => {
    let isCurrent = true;
    const timer = setTimeout(() => {
      api("GET", `/worktrees?path=${encodeURIComponent(directory)}`)
        .then((answer) => { if (isCurrent) setListing(answer); })
        .catch((failure) => { if (isCurrent) setListing({ worktrees: [], error: failure.message }); });
    }, WORKTREE_LISTING_DELAY_MS);
    return () => { isCurrent = false; clearTimeout(timer); };
  }, [directory]);
  return listing;
}

const worktreeLabel = (worktree) => {
  const branch = worktree.branch || t("HEAD détachée");
  const main = worktree.main ? ` (${t("principal")})` : "";
  return `${baseName(worktree.path)} · ${branch}${main}`;
};

// Where the run works in the repository of its directory: the directory as it is, one of the
// worktrees already there (with what the user set up in it: builds, dependencies...), or a new
// worktree on a new branch (`execute_workflow.py --worktree`).
function WorktreePicker({ directory, choice, onChoice, newName, onNewName }) {
  const { worktrees, error } = useWorktrees(directory);
  const choiceIsListed = !choice || choice === NEW_WORKTREE || worktrees.some((worktree) => worktree.path === choice);
  return html`<label><span>${t("Worktree git")} <span class="dim">· ${error ? t("le dossier n'est pas dans un dépôt git") : t("pour isoler le run ou réutiliser un worktree déjà configuré")}</span></span>
    <div class="dirrow">
      <select value=${choice} disabled=${Boolean(error) && !choice} onChange=${(event) => onChoice(event.target.value)}>
        <option value="">${t("aucun : le dossier tel quel")}</option>
        ${worktrees.map((worktree) => html`<option key=${worktree.path} value=${worktree.path} title=${worktree.path}>${worktreeLabel(worktree)}</option>`)}
        ${!choiceIsListed && html`<option value=${choice}>${baseName(choice)} · ${t("introuvable")}</option>`}
        <option value=${NEW_WORKTREE}>${t("nouveau worktree…")}</option>
      </select>
      ${choice === NEW_WORKTREE && html`<input value=${newName} placeholder=${t("nom de la nouvelle branche")} spellcheck="false"
        onInput=${(event) => onNewName(event.target.value)} />`}
    </div></label>`;
}

// What `--worktree` gets: the path of the chosen worktree, the branch of a new one, or nothing.
const worktreeArgument = (choice, newName) => (choice === NEW_WORKTREE ? newName.trim() : choice);

// Dialog of the "Exécuter" button. The run window is opened at the click (a window opened
// after the server's answer would be blocked as a popup), then sent to the run.
export function LaunchDialog({ names, current, clients, defaultDirectory, onClose }) {
  const saved = loadLaunchSettings();
  const [workflow, setWorkflow] = useState(current || names[0] || "");
  const [client, setClient] = useState(saved.client || "");
  const [directory, setDirectory] = useState(saved.directory || defaultDirectory || "");
  const [worktreeChoice, setWorktreeChoice] = useState(saved.worktreeChoice || "");
  const [newWorktree, setNewWorktree] = useState(saved.newWorktree || "");
  const [isBrowsing, setIsBrowsing] = useState(false);
  const [isStarting, setIsStarting] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    const closeOnEscape = (event) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [onClose]);

  const launch = async (event) => {
    event.preventDefault();
    const runWindow = window.open("", "_blank", RUN_WINDOW_FEATURES);
    if (runWindow) runWindow.document.body.textContent = t("Démarrage…");
    setIsStarting(true);
    setError("");
    try {
      const worktree = worktreeArgument(worktreeChoice, newWorktree);
      const { id } = await api("POST", "/runs", { workflow, client, directory, worktree });
      saveLaunchSettings({ client, directory, worktreeChoice, newWorktree });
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
        <select value=${workflow} onChange=${(event) => setWorkflow(event.target.value)}>
          ${names.map((name) => html`<option key=${name} value=${name}>${name}</option>`)}</select></label>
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
      <${WorktreePicker} directory=${directory || defaultDirectory || "."} choice=${worktreeChoice} onChoice=${setWorktreeChoice}
        newName=${newWorktree} onNewName=${setNewWorktree} />
      <div class="dim hint">${t("Les questions des scripts (ask_user) s'affichent dans la fenêtre de suivi du run.")}</div>
      ${error && html`<div class="err">${error}</div>`}
      <div class="row0"><span class="grow"></span>
        <button type="button" onClick=${onClose}>${t("Annuler")}</button>
        <button class="primary" disabled=${!workflow || isStarting || (worktreeChoice === NEW_WORKTREE && !newWorktree.trim())}>${isStarting ? t("Démarrage…") : t("▶ Lancer")}</button></div>
    </form>
  </div>`;
}

const IMAGE_FILE = /\.(png|jpe?g|gif|bmp|webp|svg|ico)$/i;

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

const NO_ANSWER = { choices: [], text: "" };

// The questions of a form (`ask_questions`, `ask_form.py`): each one with its choices as buttons
// (several can be picked) and a field for another answer. `answers` holds, for each question,
// `{choices: [picked], text}`.
function FormQuestions({ questions, answers, onChange, onKeyDown }) {
  const answerOf = (index) => answers[index] || NO_ANSWER;
  const change = (index, changes) => onChange(questions.map((question, i) =>
    i === index ? { ...answerOf(i), ...changes } : answerOf(i)));
  const togglePick = (index, choice) => {
    const picked = answerOf(index).choices;
    const isPicked = picked.includes(choice);
    change(index, { choices: isPicked ? picked.filter((other) => other !== choice) : [...picked, choice] });
  };
  return html`<div class="qform">
    <div class="dim">${t("Clique une ou plusieurs réponses, ou écris la tienne. Aucune réponse n'est obligatoire.")}</div>
    ${questions.map((question, index) => html`<div key=${index} class="qask">
      <div class="qasktext"><span class="qnumber">${index + 1}.</span><${Markdown} text=${question.question} /></div>
      ${question.choices.length > 0 && html`<div class="qchoices">${question.choices.map((choice) => html`
        <button type="button" key=${choice} class=${answerOf(index).choices.includes(choice) ? "picked" : ""}
          onClick=${() => togglePick(index, choice)}>${choice}</button>`)}</div>`}
      <textarea rows="1" class=${answerOf(index).text.trim() ? "filled" : ""} value=${answerOf(index).text} onKeyDown=${onKeyDown}
        onInput=${(event) => change(index, { text: event.target.value })}
        placeholder=${t("Autre réponse, ou précision…")} />
    </div>`)}
  </div>`;
}

// Whether a question does not fit in its panel (a long text, a form of many questions):
// "agrandir" is then offered. Measured after each render and when the window is resized.
function useOverflows(elementRefs) {
  const [overflows, setOverflows] = useState(false);
  const measure = () => setOverflows(elementRefs.some(({ current }) =>
    current && current.scrollHeight > current.clientHeight + 1));
  useLayoutEffect(measure);
  useEffect(() => {
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, []);
  return overflows;
}

// "agrandir" shows the question over the whole window, answer fields included; Escape or
// "réduire" puts it back in the side pane.
function useExpanded(questionId) {
  const [expanded, setExpanded] = useState(false);
  useEffect(() => setExpanded(false), [questionId]);
  useEffect(() => {
    if (!expanded) return undefined;
    const reduceOnEscape = (event) => { if (event.key === "Escape") setExpanded(false); };
    window.addEventListener("keydown", reduceOnEscape);
    return () => window.removeEventListener("keydown", reduceOnEscape);
  }, [expanded]);
  return [expanded, setExpanded];
}

// The oldest question waiting for an answer: its text (Markdown), the files shown with it
// (images previewed), and the answer: text, pasted images, dropped or picked files. A form
// (several questions asked at once) shows its questions instead of the text field.
export function QuestionPanel({ runId, questions, onAnswered }) {
  const question = questions[0];
  const [expanded, setExpanded] = useExpanded(question?.id);
  const panel = useRef();
  const questionText = useRef();
  const overflows = useOverflows([panel, questionText]);
  const [text, setText] = useState("");
  const [formAnswers, setFormAnswers] = useState([]);
  const [files, setFiles] = useState([]);
  const [isSending, setIsSending] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  const [error, setError] = useState("");
  const textarea = useRef();
  const picker = useRef();
  useEffect(() => {
    setText(""); setFormAnswers([]); setFiles([]); setError("");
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
  const form = question.form;
  // `stopped`: the user also asks for no more questions (a form asked with `allow_stop`).
  const send = async (stopped) => {
    setIsSending(true);
    try {
      await api("POST", `${runPath}/answer`, {
        question: question.id, text, files: files.map(({ name, data }) => ({ name, data })),
        answers: formAnswers, stopped });
      onAnswered(question.id);
    } catch (failure) { setError(failure.message); }
    setIsSending(false);
  };
  const onKeyDown = (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) { event.preventDefault(); send(false); }
  };
  const onPaste = (event) => {
    const pastedFiles = [...event.clipboardData.files];
    if (pastedFiles.length) { event.preventDefault(); addFiles(pastedFiles); }
  };
  const onDragOver = (event) => { event.preventDefault(); setIsDragging(true); };
  const onDrop = (event) => { event.preventDefault(); setIsDragging(false); addFiles(event.dataTransfer.files); };

  const panelClass = "question" + (form ? " form" : "") + (isDragging ? " dragging" : "") + (expanded ? " expanded" : "");
  const questionPanel = html`<div ref=${panel} class=${panelClass}
      onDragOver=${onDragOver} onDragLeave=${() => setIsDragging(false)} onDrop=${onDrop}>
    <div class="qhead">❓ ${t(form ? "Le workflow te pose des questions" : "Le workflow te pose une question")}
      ${questions.length > 1 && html`<span class="dim"> · ${t("{count} en attente", { count: questions.length })}</span>`}
      <span class="grow"></span>
      ${expanded
        ? html`<button type="button" class="small" onClick=${() => setExpanded(false)} title=${t("remettre la question dans le panneau (Échap)")}>${t("réduire ⤡")}</button>`
        : overflows && html`<button type="button" class="small" onClick=${() => setExpanded(true)} title=${t("afficher la question en grand")}>${t("agrandir ⤢")}</button>`}</div>
    ${!form && html`<div ref=${questionText} class="qtext"><${Markdown} text=${question.question} /></div>`}
    ${question.files?.length > 0 && html`<div class="qfiles">${question.files.map((path, index) => html`
      <a key=${index} href=${shownFileUrl(index)} target="_blank" title=${path}>
        ${IMAGE_FILE.test(path) ? html`<img src=${shownFileUrl(index)} />` : html`📄 ${baseName(path)}`}</a>`)}</div>`}
    ${form && html`<${FormQuestions} questions=${form.questions} answers=${formAnswers}
      onChange=${setFormAnswers} onKeyDown=${onKeyDown} />`}
    ${!form && html`<textarea ref=${textarea} rows="4" value=${text} onInput=${(event) => setText(event.target.value)}
      onKeyDown=${onKeyDown} onPaste=${onPaste}
      placeholder=${t("Ta réponse… Ctrl/⌘+Entrée pour envoyer. Colle une capture ou dépose des fichiers ici.")} />`}
    ${files.length > 0 && html`<div class="attached">${files.map((file, index) => html`
      <span key=${index} class="chip" title=${file.name}>
        ${file.preview ? html`<img src=${file.preview} />` : "📄"} ${file.name}
        <span class="x" title=${t("retirer")} onClick=${() => removeFile(index)}>×</span></span>`)}</div>`}
    <div class="qactions">
      <button type="button" onClick=${() => picker.current.click()}>${t("📎 Joindre des fichiers")}</button>
      <input type="file" multiple hidden ref=${picker} onChange=${(event) => { addFiles(event.target.files); event.target.value = ""; }} />
      <span class="grow"></span>
      <span class="qsend">
        ${form?.allow_stop && html`<button type="button" disabled=${isSending}
          onClick=${() => send(true)}>${t("Envoyer et arrêter les questions")}</button>`}
        <button class="primary" disabled=${isSending} onClick=${() => send(false)}>${t("Envoyer")}</button>
      </span>
    </div>
    ${error && html`<div class="err">${error}</div>`}
  </div>`;
  if (!expanded) return questionPanel;
  return html`<div class="overlay" onClick=${() => setExpanded(false)}>
    <div class="qexpanded" onClick=${(event) => event.stopPropagation()}>${questionPanel}</div>
  </div>`;
}
