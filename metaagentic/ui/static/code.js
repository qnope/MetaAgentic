// Syntax highlighting (highlight.js) of the scripts of script steps and of the code blocks of
// Markdown (prompts, chat replies), and the code editor of script steps
// (react-simple-code-editor: a textarea over the highlighted code).
import React, { useState, useEffect, useRef } from "react";
import htm from "htm";
import hljs from "highlight.js/lib/core";
import python from "highlight.js/lib/languages/python";
import bash from "highlight.js/lib/languages/bash";
import powershell from "highlight.js/lib/languages/powershell";
import json from "highlight.js/lib/languages/json";
import javascript from "highlight.js/lib/languages/javascript";
import Editor from "react-simple-code-editor";
import { useSaveOnUnmount } from "./save_on_leave.js";

const html = htm.bind(React.createElement);

hljs.registerLanguage("python", python);
hljs.registerLanguage("bash", bash);
hljs.registerLanguage("powershell", powershell);
hljs.registerLanguage("json", json);
hljs.registerLanguage("javascript", javascript);

// Languages of script steps (`INTERPRETER_COMMANDS` in steps/script.py) that highlight.js
// knows under another name.
const HIGHLIGHT_NAMES = { sh: "bash", pwsh: "powershell" };
const DEFAULT_SCRIPT_LANGUAGE = "python";
const TAB_SIZE = 4;
const EDITOR_PADDING = 8;

function escapeHtml(text) {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

// The code as HTML with highlight.js classes; plain (escaped) for a language it does not know.
export function highlightCode(code, language) {
  const name = HIGHLIGHT_NAMES[language] || language;
  if (!name || !hljs.getLanguage(name)) return escapeHtml(code);
  return hljs.highlight(code, { language: name, ignoreIllegals: true }).value;
}

// The script of a script step, highlighted in its language. Like the other text fields, it is
// saved when it loses the focus, on Ctrl/⌘+Enter or when it disappears; Tab indents.
export function ScriptEditor({ label, value, language, onCommit }) {
  const saved = value ?? "";
  const [code, setCode] = useState(saved);
  const isEdited = useRef(false);  // typed in since the last save
  useEffect(() => setCode(saved), [saved]);
  const edit = (text) => { isEdited.current = true; setCode(text); };
  const commit = () => { isEdited.current = false; if (code !== saved) onCommit(code); };
  useSaveOnUnmount(() => { if (isEdited.current) commit(); });
  const onKeyDown = (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) { event.preventDefault(); commit(); }
  };
  const highlight = (text) => highlightCode(text, language || DEFAULT_SCRIPT_LANGUAGE);
  return html`<div class="field"><label>${label}</label>
    <div class="code">
      <${Editor} value=${code} onValueChange=${edit} highlight=${highlight} onBlur=${commit} onKeyDown=${onKeyDown}
        padding=${EDITOR_PADDING} tabSize=${TAB_SIZE} insertSpaces=${true} textareaClassName="code-input" preClassName="hljs" />
    </div></div>`;
}
