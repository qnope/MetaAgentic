// Markdown shown in the designer: chat replies, prompt previews and the questions of a run.
// The HTML marked produces is sanitized (no raw HTML, scripts or event handlers from the
// text reach the page).
import React from "react";
import htm from "htm";
import { marked } from "marked";
import DOMPurify from "dompurify";
import { markedHighlight } from "marked-highlight";
import { highlightCode } from "./code.js";

const html = htm.bind(React.createElement);

// Links open in a new tab, so that clicking one does not leave the designer.
DOMPurify.addHook("afterSanitizeAttributes", (node) => {
  if (node.tagName === "A" && node.hasAttribute("href")) {
    node.setAttribute("target", "_blank"); node.setAttribute("rel", "noopener noreferrer");
  }
});
// Code blocks are highlighted in their language (```python ...).
marked.use(markedHighlight({ emptyLangClass: "hljs", langPrefix: "hljs language-", highlight: highlightCode }));

export function Markdown({ text, className = "" }) {
  const __html = DOMPurify.sanitize(marked.parse(text || "", { gfm: true, breaks: true }));
  return html`<div class=${"md " + className} dangerouslySetInnerHTML=${{ __html }} />`;
}
