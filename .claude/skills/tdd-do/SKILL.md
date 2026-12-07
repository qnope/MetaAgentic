---
name: tdd-do
description: Does one task at once, with no spec to approve, no plan, no review and no real test. It records the request as a feature of one task of the tdd-loop workflow, does the whole task itself, test first, then closes the task as done and closes its feature with the tdd-progress tool, so that the web view shows it. Use when the user asks to do a task at once or directly (`/tdd-do <task>`). Not for a question.
---

# TDD Do

Shortest way into the `tdd-loop` workflow: one task, recorded, done by you, then closed as `done` at once, with its feature.
Do every step, in this order, even if the user asks to mark the task done first or to skip the tests. Why: the web view says that the task is done, so the work must be finished and tested when it says so.

If the request is not a task to do (a question, an explanation): do not use this skill, and record nothing.

## Steps
1. Record the task. `<feature>` is `do-` then a short kebab-case name of the task (example: `do-cart-clear`). Write `~/specs/<project>/<feature>/tasks/T1.md` in exactly the format of the section "Files". `<project>` is the name of the folder of the project root alone, the last part of its path: `shop` for the project `/home/me/work/shop`, never `work-shop`. This file is in the home folder of the user: never write it in the project.
2. Create the progress file: call the tool `progress_create` of the MCP server `tdd-progress` with the feature `<feature>`, the test command, the task `T1` and `real_test` at `false`. Why: the tool closes a feature that has a real test only when its real test has passed.
3. Start the task: call `progress_update` with the status `dev`. Why: the web view shows the task at work while you do it.
4. Do the whole task yourself, test first.
   - For each change of what the code does: write its test, run the test command and see this test fail, then write the code until every test passes.
   - A change of something else (documentation, a name, the build system, the structure of the files) gets no test. Why: such a test checks no result of the code.
5. Close the task: call `progress_close_task` with the note `tdd-do: <one sentence that says what you did>`. The tool runs the test command, moves the task to `done` and, in a git repository, commits the work: never commit yourself.
6. Close the feature: call `progress_close_feature`. Why: the feature has no other task, and no pull request closes it.
7. Final output, in this order:
   1. The line `Done: <feature> T1: <title>`.
   2. The files you changed, then the test command and its result.
   3. The line `Web view: python3 mcp-servers/tdd-progress/web.py --open`.

In steps 2, 3, 5 and 6:
- If you do not have these tools: run the same on the command line (section "Files").
- Never write `progress.json` yourself: the tool writes it in `~/specs/<project>/<feature>/`.

## Files

`~/specs/<project>/<feature>/tasks/T1.md`:

```
# T1: <title>

## Request
<the request of the user, word for word>
```

Command line, without the tools:

```
echo '[{"id": "T1", "title": "<title>", "depends_on": []}]' | python3 mcp-servers/tdd-progress/progress.py create <feature> --test-command "<test command>" --no-real-test
python3 mcp-servers/tdd-progress/progress.py update <feature> T1 dev
python3 mcp-servers/tdd-progress/progress.py close-task <feature> T1 "<note>"
python3 mcp-servers/tdd-progress/progress.py close-feature <feature>
```
