"""The HTML page in which an `ask_user` question is asked (see `ask_browser.py`).

`{{QUESTION}}` is replaced by the question and `{{CONFIG}}` by a JSON object
`{"files": [{"name", "path", "image"}], "question", "answered": bool, "form"}`. `form` is null for a
single question, else `{"questions": [{"question", "choices"}], "allow_stop": bool}`: the
page then shows each question with its choices as buttons and a field for another answer,
and sends `answers` (one `{"choices": [picked], "text"}` per question) and `stopped`.

Questions are Markdown: shown as plain text at first, then rendered once `marked` and
`DOMPurify` are loaded from a CDN (sanitized: no raw HTML or script from the question runs).
Without internet the plain text stays.
"""

PAGE_TEMPLATE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>MetaAgentic · question</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body { margin: 0; font: 15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif;
  background: #15171c; color: #e6e8ee; display: flex; justify-content: center; }
main { width: min(860px, 100%); padding: 28px 24px 40px; }
h1 { font-size: 12px; letter-spacing: .08em; text-transform: uppercase; color: #8a90a0;
  margin: 0 0 10px; font-weight: 600; }
.question { white-space: pre-wrap; background: #1e2129; border: 1px solid #2c303b;
  border-radius: 10px; padding: 14px 16px; margin-bottom: 16px; }
.shown { display: flex; flex-wrap: wrap; gap: 10px; margin: -4px 0 16px; }
.shown a { color: #8ab4ff; }
.shown img { max-width: 260px; max-height: 180px; border-radius: 6px; display: block;
  border: 1px solid #2c303b; }
textarea { width: 100%; min-height: 170px; resize: vertical; background: #0f1115;
  color: #e6e8ee; border: 1px solid #2c303b; border-radius: 10px; padding: 12px 14px;
  font: inherit; outline: none; }
textarea:focus { border-color: #5b8def; }
.drop { margin-top: 12px; border: 2px dashed #39404f; border-radius: 10px; padding: 14px;
  text-align: center; color: #8a90a0; }
body.dragging .drop { border-color: #5b8def; color: #cfe0ff; background: #1b2438; }
.drop button { background: none; border: none; color: #8ab4ff; cursor: pointer;
  font: inherit; text-decoration: underline; padding: 0; }
.files { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 12px; }
.file { position: relative; background: #1e2129; border: 1px solid #2c303b;
  border-radius: 8px; padding: 6px; width: 150px; font-size: 12px; color: #b8bdc9; }
.file img { width: 100%; height: 96px; object-fit: cover; border-radius: 4px; display: block; }
.file .icon { height: 96px; display: flex; align-items: center; justify-content: center;
  font-size: 30px; color: #5b6272; }
.file .name { margin-top: 4px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.file .rm { position: absolute; top: 2px; right: 4px; background: #000a; border: none;
  color: #fff; border-radius: 50%; width: 22px; height: 22px; cursor: pointer; }
.ask { background: #1e2129; border: 1px solid #2c303b; border-radius: 10px;
  padding: 12px 14px; margin-bottom: 12px; }
.asktext { white-space: pre-wrap; font-weight: 600; margin-bottom: 8px; }
.rendered { white-space: normal; }
.rendered > :first-child { margin-top: 0; } .rendered > :last-child { margin-bottom: 0; }
.rendered p, .rendered ul, .rendered ol, .rendered pre, .rendered blockquote, .rendered table { margin: 8px 0; }
.rendered h1, .rendered h2, .rendered h3, .rendered h4 { margin: 14px 0 6px; font-size: 1.1em;
  text-transform: none; letter-spacing: normal; color: inherit; }
.rendered code { font-family: ui-monospace, monospace; font-size: 13px; background: #0f1115;
  padding: 1px 4px; border-radius: 4px; }
.rendered pre { background: #0f1115; padding: 10px; border-radius: 6px; overflow: auto; }
.rendered pre code { padding: 0; }
.rendered a { color: #8ab4ff; }
.rendered blockquote { border-left: 3px solid #39404f; padding-left: 10px; color: #8a90a0; }
.rendered table { border-collapse: collapse; }
.rendered th, .rendered td { border: 1px solid #39404f; padding: 4px 8px; }
.choices { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 8px; }
.choices:empty { display: none; }
.choice { background: #0f1115; color: #e6e8ee; border: 1px solid #39404f; border-radius: 16px;
  padding: 5px 14px; font: inherit; cursor: pointer; text-align: left; }
.choice:hover { border-color: #5b8def; }
.choice.picked { background: #24406f; border-color: #5b8def; }
textarea.other { min-height: 0; }
textarea.other.filled { background: #24406f; border-color: #5b8def; box-shadow: inset 3px 0 0 #5b8def; }
#formhint { margin-bottom: 10px; }
.stop { background: none; color: #e6e8ee; border: 1px solid #39404f; border-radius: 8px;
  padding: 9px 16px; font: inherit; cursor: pointer; }
.stop:disabled { opacity: .5; cursor: default; }
[hidden] { display: none !important; }
.actions { display: flex; align-items: center; gap: 14px; margin-top: 16px; }
.send { background: #5b8def; color: #fff; border: none; border-radius: 8px;
  padding: 9px 20px; font: inherit; font-weight: 600; cursor: pointer; }
.send:disabled { opacity: .5; cursor: default; }
.hint { color: #8a90a0; font-size: 13px; }
.sent { background: #17301f; border: 1px solid #2d5a3a; color: #b6e3c1; border-radius: 10px;
  padding: 14px 16px; }
.error { color: #ff8a8a; }
</style></head>
<body>
<main>
  <h1>MetaAgentic · question</h1>
  <div class="question" data-markdown>{{QUESTION}}</div>
  <div class="shown" id="shown"></div>
  <div id="form">
    <div class="hint" id="formhint" data-text="formhint" hidden></div>
    <div id="questions"></div>
    <textarea id="text" autofocus></textarea>
    <div class="drop"><span data-text="drop"></span>
      <button type="button" id="pick" data-text="pick"></button>
      <input type="file" id="input" multiple hidden></div>
    <div class="files" id="files"></div>
    <div class="actions">
      <button class="send" id="send" data-text="send"></button>
      <button class="stop" id="stop" data-text="stop" hidden></button>
      <span class="hint" data-text="hint"></span>
      <span class="error" id="error"></span>
    </div>
  </div>
</main>
<script>
const config = {{CONFIG}};
const attached = [];
const $ = (id) => document.getElementById(id);

// Texts of the page, in the browser's language (French or English).
const TEXTS = {
  fr: { answer: "Ta réponse…", drop: "Colle une image (Ctrl+V / ⌘V), glisse des fichiers ici, ou",
        pick: "choisis des fichiers", send: "Envoyer", hint: "Ctrl+Entrée / ⌘+Entrée pour envoyer",
        remove: "Retirer", sent: "Réponse envoyée. Tu peux fermer cet onglet.",
        formhint: "Clique une ou plusieurs réponses, ou écris la tienne. Aucune réponse n'est obligatoire.",
        other: "Autre réponse, ou précision…", stop: "Envoyer et arrêter les questions" },
  en: { answer: "Your answer…", drop: "Paste an image (Ctrl+V / ⌘V), drop files here, or",
        pick: "choose files", send: "Send", hint: "Ctrl+Enter / ⌘+Enter to send",
        remove: "Remove", sent: "Answer sent. You can close this tab.",
        formhint: "Click one or several answers, or write your own. No answer is mandatory.",
        other: "Another answer, or a detail…", stop: "Send and stop the questions" },
};
const language = (navigator.language || "").toLowerCase().startsWith("fr") ? "fr" : "en";
const labels = TEXTS[language];
document.documentElement.lang = language;
document.querySelector(".question").dataset.markdown = config.question;
document.querySelectorAll("[data-text]").forEach((element) => { element.textContent = labels[element.dataset.text]; });
$("text").placeholder = labels.answer;

config.files.forEach((f, i) => {
  const link = document.createElement("a");
  link.href = "file/" + i; link.target = "_blank"; link.title = f.path;
  if (f.image) { const img = document.createElement("img"); img.src = link.href; img.alt = f.name; link.append(img); }
  else link.textContent = f.name;
  $("shown").append(link);
});

// For a form: what the user answered to each question, {choices: [picked], text}.
const formAnswers = [];
function showQuestion(question, index) {
  const answer = { choices: [], text: "" };
  formAnswers.push(answer);
  const block = document.createElement("div"); block.className = "ask";
  const title = document.createElement("div"); title.className = "asktext";
  title.textContent = `${index + 1}. ${question.question}`;
  title.dataset.markdown = `${index + 1}\\. ${question.question}`;
  const choices = document.createElement("div"); choices.className = "choices";
  question.choices.forEach((choice) => {
    const button = document.createElement("button"); button.type = "button";
    button.className = "choice"; button.textContent = choice;
    button.onclick = () => {
      const isPicked = button.classList.toggle("picked");
      answer.choices = isPicked ? [...answer.choices, choice] : answer.choices.filter((picked) => picked !== choice);
    };
    choices.append(button);
  });
  const other = document.createElement("textarea"); other.className = "other"; other.rows = 1;
  other.placeholder = labels.other;
  other.oninput = () => {
    answer.text = other.value;
    // A typed answer is highlighted like a picked choice, so the user sees the question is answered.
    other.classList.toggle("filled", other.value.trim() !== "");
  };
  block.append(title, choices, other);
  $("questions").append(block);
}
function showForm(form) {
  document.querySelector(".question").hidden = true;
  $("text").hidden = true;
  $("formhint").hidden = false;
  $("stop").hidden = !form.allow_stop;
  form.questions.forEach(showQuestion);
  document.querySelector(".other")?.focus();
}

function render() {
  const box = $("files"); box.innerHTML = "";
  attached.forEach((file, i) => {
    const el = document.createElement("div"); el.className = "file";
    if (file.type.startsWith("image/")) {
      const img = document.createElement("img"); img.src = URL.createObjectURL(file); el.append(img);
    } else { const icon = document.createElement("div"); icon.className = "icon"; icon.textContent = "📄"; el.append(icon); }
    const name = document.createElement("div"); name.className = "name"; name.textContent = file.name; name.title = file.name;
    const rm = document.createElement("button"); rm.className = "rm"; rm.textContent = "×"; rm.title = labels.remove;
    rm.onclick = () => { attached.splice(i, 1); render(); };
    el.append(name, rm); box.append(el);
  });
}
function add(files) {
  for (const file of files) {
    if (!file.name || file.name === "image.png") {
      const stamp = new Date().toISOString().replace(/[-:]/g, "").replace("T", "-").slice(0, 15);
      const ext = (file.type.split("/")[1] || "png").replace("jpeg", "jpg");
      attached.push(new File([file], `capture-${stamp}-${attached.length + 1}.${ext}`, { type: file.type }));
    } else attached.push(file);
  }
  render();
}

document.addEventListener("paste", (e) => {
  const files = [...(e.clipboardData?.files || [])];
  if (files.length) { e.preventDefault(); add(files); }
});
let depth = 0;
document.addEventListener("dragenter", (e) => { e.preventDefault(); depth++; document.body.classList.add("dragging"); });
document.addEventListener("dragleave", () => { if (--depth <= 0) { depth = 0; document.body.classList.remove("dragging"); } });
document.addEventListener("dragover", (e) => e.preventDefault());
document.addEventListener("drop", (e) => {
  e.preventDefault(); depth = 0; document.body.classList.remove("dragging");
  add([...(e.dataTransfer?.files || [])]);
});
$("pick").onclick = () => $("input").click();
$("input").onchange = (e) => { add([...e.target.files]); e.target.value = ""; };
document.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send(false); }
});
$("send").onclick = () => send(false);
$("stop").onclick = () => send(true);

const base64 = (file) => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(String(reader.result).split(",")[1] || "");
  reader.onerror = () => reject(reader.error);
  reader.readAsDataURL(file);
});
function sent() {
  const done = document.createElement("div"); done.className = "sent"; done.textContent = labels.sent;
  $("form").replaceChildren(done);
}
async function send(stopped) {
  if ($("send").disabled) return;
  $("send").disabled = true; $("stop").disabled = true; $("error").textContent = "";
  try {
    const files = await Promise.all(attached.map(async (f) => ({ name: f.name, data: await base64(f) })));
    const r = await fetch("answer", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: $("text").value, files, answers: formAnswers, stopped }) });
    if (!r.ok) throw new Error(await r.text());
    sent();
  } catch (err) {
    $("error").textContent = String(err.message || err);
    $("send").disabled = false; $("stop").disabled = false;
  }
}
if (config.form) showForm(config.form);
if (config.answered) sent();
</script>
<script type="module">
// The questions are Markdown: rendered once the libraries are loaded, else left as plain text.
try {
  const [{ marked }, { default: DOMPurify }] = await Promise.all([
    import("https://esm.sh/marked@18.4.2"), import("https://esm.sh/dompurify@3.5.1")]);
  DOMPurify.addHook("afterSanitizeAttributes", (node) => {
    if (node.tagName === "A" && node.hasAttribute("href")) {
      node.setAttribute("target", "_blank"); node.setAttribute("rel", "noopener noreferrer");
    }
  });
  document.querySelectorAll("[data-markdown]").forEach((element) => {
    element.innerHTML = DOMPurify.sanitize(marked.parse(element.dataset.markdown, { gfm: true, breaks: true }));
    element.classList.add("rendered");
  });
} catch (error) {
  console.warn("Markdown not rendered:", error);
}
</script>
</body></html>
"""
