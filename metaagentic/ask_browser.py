"""Asks an `ask_user` question in a browser window instead of the terminal.

A terminal only passes text: in a browser page the user can also paste an image (a
screenshot, Ctrl+V / Cmd+V), drag and drop files, pick them, and type several lines. The
page is served on `127.0.0.1` (OS-chosen port) under a random token, opened with
`webbrowser`, and answers with `{"text", "files": [{"name", "data": base64}]}`: the files
are saved under `<tmp>/metaagentic-uploads/<time>-<random>/` and the paths returned.
Standard library only, so it works the same on Linux, macOS and Windows.
"""
from __future__ import annotations

import base64
import html
import json
import mimetypes
import os
import re
import secrets
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

#: Largest answer accepted (files included, base64), in bytes.
MAX_ANSWER = 200 * 1024 * 1024


def ask_in_browser(question: str, files: list[str] = (),
                   opener: Callable[[str], object] = webbrowser.open,
                   announce: Callable[[str], object] = print) -> tuple[str, list[str]]:
    """Shows `question` (and `files`: images are previewed, others can be opened) in a
    browser page and waits for the answer; returns `(text, paths of the attached files)`.
    `announce` gets a line naming the page's URL (to open it by hand if needed)."""
    token = secrets.token_urlsafe(16)
    done = threading.Event()
    answer: dict = {}
    shown = [os.fspath(f) for f in files]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # no access log on the terminal
            pass

        def _send(self, code: int, body: bytes, content_type: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            parts = self.path.split("?")[0].strip("/").split("/")
            if parts[0] != token:
                return self._send(404, b"not found", "text/plain")
            if len(parts) == 1 and not self.path.split("?")[0].endswith("/"):
                self.send_response(301)  # relative links of the page need the slash
                self.send_header("Location", f"/{token}/")
                self.send_header("Content-Length", "0")
                return self.end_headers()
            if len(parts) == 1:
                return self._send(200, _page(question, shown, done.is_set()).encode("utf-8"),
                                  "text/html; charset=utf-8")
            if len(parts) == 3 and parts[1] == "file" and parts[2].isdigit() \
                    and int(parts[2]) < len(shown):
                path = shown[int(parts[2])]
                try:
                    with open(path, "rb") as f:
                        data = f.read()
                except OSError:
                    return self._send(404, b"cannot read the file", "text/plain")
                kind = mimetypes.guess_type(path)[0] or "application/octet-stream"
                return self._send(200, data, kind)
            self._send(404, b"not found", "text/plain")

        def do_POST(self):
            if self.path.strip("/") != f"{token}/answer":
                return self._send(404, b"not found", "text/plain")
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_ANSWER:
                return self._send(413, b"answer too large", "text/plain")
            if done.is_set():
                return self._send(409, b"already answered", "text/plain")
            try:
                data = json.loads(self.rfile.read(length).decode("utf-8"))
                answer["text"] = str(data.get("text", ""))
                answer["files"] = _save(data.get("files") or [])
            except (ValueError, TypeError, AttributeError, OSError) as e:
                return self._send(400, f"invalid answer: {e}".encode(), "text/plain")
            done.set()
            self._send(200, b'{"ok": true}', "application/json")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    url = f"http://127.0.0.1:{server.server_address[1]}/{token}/"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        announce(f"Answer in your browser: {url}")
        try:
            opener(url)
        except Exception:  # no browser: the URL above can still be opened by hand
            pass
        while not done.wait(0.2):  # a timeout keeps Ctrl+C working on Windows
            pass
        time.sleep(0.2)  # lets the page get its confirmation
    finally:
        server.shutdown()
        server.server_close()
    return answer["text"], answer["files"]


def _save(files: list) -> list[str]:
    """Writes the uploaded files (`{"name", "data": base64}`) to a new folder; their paths."""
    if not files:
        return []
    root = os.path.join(tempfile.gettempdir(), "metaagentic-uploads")
    os.makedirs(root, exist_ok=True)
    folder = tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S-"), dir=root)
    paths = []
    for i, item in enumerate(files):
        name = _safe_name(str(item.get("name") or f"file-{i + 1}"))
        stem, ext = os.path.splitext(name)
        path, n = os.path.join(folder, name), 1
        while os.path.exists(path):
            n += 1
            path = os.path.join(folder, f"{stem}-{n}{ext}")
        with open(path, "wb") as f:
            f.write(base64.b64decode(str(item.get("data", "")), validate=True))
        paths.append(path)
    return paths


def _safe_name(name: str) -> str:
    """A file name valid on every OS (no folder, no reserved character)."""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", os.path.basename(name)).strip(" .")
    return name[:120] or "file"


def _page(question: str, files: list[str], answered: bool) -> str:
    config = json.dumps({"files": [{"name": os.path.basename(f), "path": f,
                                    "image": (mimetypes.guess_type(f)[0] or "")
                                    .startswith("image/")} for f in files],
                         "answered": answered}).replace("<", "\\u003c")
    return _PAGE.replace("{{QUESTION}}", html.escape(question)).replace("{{CONFIG}}", config)


_PAGE = """<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"><title>MetaAgentic · question</title>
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
  <div class="question">{{QUESTION}}</div>
  <div class="shown" id="shown"></div>
  <div id="form">
    <textarea id="text" placeholder="Ta réponse…" autofocus></textarea>
    <div class="drop">Colle une image (Ctrl+V / ⌘V), glisse des fichiers ici,
      ou <button type="button" id="pick">choisis des fichiers</button>
      <input type="file" id="input" multiple hidden></div>
    <div class="files" id="files"></div>
    <div class="actions">
      <button class="send" id="send">Envoyer</button>
      <span class="hint">Ctrl+Entrée / ⌘+Entrée pour envoyer</span>
      <span class="error" id="error"></span>
    </div>
  </div>
</main>
<script>
const config = {{CONFIG}};
const attached = [];
const $ = (id) => document.getElementById(id);

config.files.forEach((f, i) => {
  const link = document.createElement("a");
  link.href = "file/" + i; link.target = "_blank"; link.title = f.path;
  if (f.image) { const img = document.createElement("img"); img.src = link.href; img.alt = f.name; link.append(img); }
  else link.textContent = f.name;
  $("shown").append(link);
});

function render() {
  const box = $("files"); box.innerHTML = "";
  attached.forEach((file, i) => {
    const el = document.createElement("div"); el.className = "file";
    if (file.type.startsWith("image/")) {
      const img = document.createElement("img"); img.src = URL.createObjectURL(file); el.append(img);
    } else { const icon = document.createElement("div"); icon.className = "icon"; icon.textContent = "📄"; el.append(icon); }
    const name = document.createElement("div"); name.className = "name"; name.textContent = file.name; name.title = file.name;
    const rm = document.createElement("button"); rm.className = "rm"; rm.textContent = "×"; rm.title = "Retirer";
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
$("text").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send(); }
});
$("send").onclick = send;

const base64 = (file) => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(String(reader.result).split(",")[1] || "");
  reader.onerror = () => reject(reader.error);
  reader.readAsDataURL(file);
});
function sent() {
  $("form").innerHTML = '<div class="sent">Réponse envoyée. Tu peux fermer cet onglet.</div>';
}
async function send() {
  $("send").disabled = true; $("error").textContent = "";
  try {
    const files = await Promise.all(attached.map(async (f) => ({ name: f.name, data: await base64(f) })));
    const r = await fetch("answer", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: $("text").value, files }) });
    if (!r.ok) throw new Error(await r.text());
    sent();
  } catch (err) { $("error").textContent = String(err.message || err); $("send").disabled = false; }
}
if (config.answered) sent();
</script>
</body></html>
"""
