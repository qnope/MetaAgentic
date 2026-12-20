// The folder of workflows the designer shows: its name above the workflow list, and the
// dialog opening another one (`POST /api/folder`), typed, picked in a folder browser or
// among the folders opened lately.
import React, { useState, useEffect } from "react";
import htm from "htm";
import { t } from "./i18n.js";
import { DirectoryBrowser } from "./launch.js";

const html = htm.bind(React.createElement);

// Folders opened lately, the latest first, kept in the browser.
const RECENT_FOLDERS_KEY = "recentWorkflowFolders";
const MOST_RECENT_FOLDERS = 8;

export function loadRecentFolders() {
  try { return JSON.parse(localStorage.getItem(RECENT_FOLDERS_KEY) || "[]"); } catch { return []; }
}

export function rememberFolder(folder) {
  if (!folder) return;
  const others = loadRecentFolders().filter((recent) => recent !== folder);
  localStorage.setItem(RECENT_FOLDERS_KEY, JSON.stringify([folder, ...others].slice(0, MOST_RECENT_FOLDERS)));
}

const baseName = (path) => path.split(/[\\/]/).filter(Boolean).pop() || path;

// The name of the folder shown, its full path in the tooltip, and the button opening another.
export function FolderBar({ folder, onOpen }) {
  return html`<div class="folderbar" title=${folder}>
    <span class="fname">📂 ${baseName(folder || "")}</span>
    <button type="button" onClick=${onOpen} title=${t("Ouvrir un autre dossier de workflows")}>${t("Ouvrir…")}</button>
  </div>`;
}

// `onOpen(path)` opens the folder and returns a promise (rejected with the server's error).
export function OpenFolderDialog({ folder, onOpen, onClose }) {
  const [path, setPath] = useState(folder || "");
  const [error, setError] = useState("");
  const [isOpening, setIsOpening] = useState(false);
  const recentFolders = loadRecentFolders().filter((recent) => recent !== folder);
  useEffect(() => {
    const closeOnEscape = (event) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [onClose]);

  const open = async (chosenPath) => {
    setIsOpening(true);
    setError("");
    try {
      await onOpen(chosenPath);
      onClose();
    } catch (failure) {
      setError(failure.message);
      setIsOpening(false);
    }
  };
  const submit = (event) => { event.preventDefault(); open(path.trim()); };
  const stopClick = (event) => event.stopPropagation();
  return html`<div class="overlay" onClick=${onClose}>
    <form class="launchdialog" onClick=${stopClick} onSubmit=${submit}>
      <div class="row0"><h3>${t("Ouvrir un dossier de workflows")}</h3><span class="grow"></span>
        <button type="button" onClick=${onClose} title=${t("fermer (Échap)")}>×</button></div>
      <label><span>${t("Dossier")} <span class="dim">· ${t("ses workflows et ceux de ses sous-dossiers")}</span></span>
        <div class="dirrow">
          <input value=${path} onInput=${(event) => setPath(event.target.value)} spellCheck=${false} autoFocus />
        </div></label>
      <${DirectoryBrowser} path=${path || folder || "."} onPick=${setPath} />
      ${recentFolders.length > 0 && html`<div class="recent">
        <div class="dim">${t("Récents")}</div>
        <div class="folders">${recentFolders.map((recent) => html`<div key=${recent} class="folderitem" title=${recent}
          onClick=${() => open(recent)}>📂 ${baseName(recent)} <span class="dim">${recent}</span></div>`)}</div>
      </div>`}
      ${error && html`<div class="err">${error}</div>`}
      <div class="row0"><span class="grow"></span>
        <button type="button" onClick=${onClose}>${t("Annuler")}</button>
        <button class="primary" disabled=${!path.trim() || isOpening}>${t("Ouvrir")}</button></div>
    </form>
  </div>`;
}
