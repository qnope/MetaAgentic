"""What a Python script step can use without importing it.

This text is given to the agents that write scripts: it is in the system prompt of the
designer chat, in the instructions of the MCP server and returned by its `script_help` tool.
"""

SCRIPT_HELP = """Python scripts get, without importing them: `json`, `sys`, `os`, `ask_user`,
`ask_user_terminal`, `ask_questions`, the
AgenticProject library (`agentic_project`, and its names directly: `create_or_get_project`,
`Project`, `Task`, `DONE`, its errors) and `context`, a dict of what references read: `input`
(workflow input: empty for a run, a box's or sub-workflow's input inside it), `previous` (this step's input, also on stdin as JSON), each step id (its latest
output) and `history` ({step id: [outputs]}). A script prints its output: a JSON object (which
may set "transition") or plain text (becomes {"output": text}).
Asking the user (there is no human step: a script does it): `a = ask_user(question,
files=[paths shown with it], open_files=False)` asks the user (a browser page by default)
and returns an `Answer`:
`a.text`, `a.files` (pathlib.Path list: files the user attached, e.g. images), `a.images`,
`str(a)` (the text), `a.to_dict()` ({"output": text, "files": [str]}). The user answers one
line, or several between two lines \"\"\", and attaches files with a line @path or by
dragging and dropping them into the terminal; a line @clipboard attaches the copied
image (screenshot); @browser (or execute_workflow.py --ask browser) asks in a browser
page where images can be pasted and files dropped. `ask_user_terminal(question, files=[],
open_files=False)` is the same but always asks in the terminal, never in a browser page
(answers as above: \"\"\" for several lines, @path, @clipboard). Typical
step: a = ask_user(context["write_spec"]["output"] + "\\n\\nApprove? ok or remarks");
print(json.dumps({**a.to_dict(), "transition": "approved" if a.text == "ok" else "changes"}))
Other languages: "$METAAGENTIC_PYTHON" -m metaagentic.ask_user "question" [--file F] [--open]
[--terminal] prints that JSON.
Several questions at once, each with suggested answers: `answers = ask_questions(questions,
allow_stop=False)`. `questions` is a list of texts or of {"question": text, "choices": [suggested
answers]} (an agent can write that list in its JSON output: give it as it is). The user sees one
form (in the terminal, one question after the other), picks one or several choices, types
another answer, or leaves a question without answer. It returns `Answers`: `answers.answers`
([{"question", "answer"}], the answer is "" when there is none), `answers.files`,
`answers.stopped` (with allow_stop=True the user can ask for no more questions),
`str(answers)` (each question followed by its answer) and `answers.to_dict()` ({"output": that
text, "answers", "files", "stopped"}). Typical step:
print(json.dumps(ask_questions(context["ask"]["questions"], allow_stop=True).to_dict()))
AgenticProject (projects stored under AGENTIC_PROJECTS_PATH, default ~/AgenticProjects):
`p = create_or_get_project(name)`; `p.specification` (str or None), `p.spec_state`
("NotCreated", "Draft", "Approved"), `p.create_specification(markdown)` (fails if it exists),
`p.approve_specification()`; `t = p.create_task(content, depends_on=[indexes], name=None)`;
`p.tasks`, `p.available_tasks` (not Done, dependencies Done); a task has `index`, `name`,
`state`, `depends_on`, `content`, `is_done`, `change_state(state)` (not "Done"),
`mark_as_done()`.
Example: p = create_or_get_project(context["project"]["output"]); ts = p.available_tasks;
print(json.dumps({"transition": "task", "index": ts[0].index, "content": ts[0].content}
if ts else {"transition": "done"}))"""
