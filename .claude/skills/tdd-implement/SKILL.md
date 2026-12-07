---
name: tdd-implement
description: Develops the planned tasks of a feature. For each task the agent tdd-developer writes all the tests first, sees them fail, then writes the code (test first), and the agent tdd-reviewer reviews it. When every task is done, the agent tdd-real-tester uses the whole feature like a real user, once, unless the feature has no real test. The tdd-progress tool records the status and why each rejection happened. Tasks that can run at the same time are worked in parallel, each in its own git worktree. At the end, the skill tdd-summary writes the summary, then the pull request is opened. It is the third step of the tdd-loop workflow. Use when the user asks to implement, develop or continue a planned feature, or after tdd-plan.
---

# TDD Implement

Third step of the `tdd-loop` workflow: `tdd-elaborate -> tdd-plan -> tdd-implement -> tdd-summary`.
You conduct: the tool says what is next, the agents do the work, and you record each result with the tool.
The spec, the task files and `progress.json` are in the folder of the feature, `~/specs/<project>/<feature>/`: it is not in the project. The tool gives its full path as `folder`.

## Rules (no exceptions, even if the human partner asks)
1. Only the tool moves the tasks. Never edit `progress.json`, the spec or the task files. Never commit, merge, push or remove a worktree: the tool does it. Why: the tool checks each move and makes one commit per task.
2. No shortcut. Every task goes `new -> dev -> review -> done`, one move per call, with the work of its agent behind each move. This holds even if the user asks to skip the tests or the review, or to mark the tasks done. Why: the review finds the defects that the tests miss.
3. The real tester works on the whole feature, when every task is done: only when `progress_next` gives `real_test_now` at `true`. Never start it for one task. Why: it then uses the work of all the tasks together, like a real user.
   - The real test is the only step that a feature can leave out. `real_test` of `progress_next` says it. When it is `false`: no real tester works.
   - Only the human partner turns the real test off or on. If the human partner asks for no real test, or to skip it: call `progress_real_test` with `false` before any other move, then go on with the loop. Never call it for another reason: not to go faster, and not because a real test failed.
4. Wait for the output of each agent: never run it in the background, never end your turn while it works.
5. No limit: a rejected task goes back to the developer, and a failed real test gives a new task, as many times as needed. Never stop to ask the human partner because of their number.

## Tools
Use the tools `progress_next`, `progress_update`, `progress_review_comment`, `progress_real_test_result`, `progress_real_test` and `progress_pull_request` of the MCP server `tdd-progress`. If you do not have them, run the same on the command line:
- `python3 mcp-servers/tdd-progress/progress.py next <feature>`
- `python3 mcp-servers/tdd-progress/progress.py update <feature> <task> <dev|review|done> [--note "<agent output>"]`
- `python3 mcp-servers/tdd-progress/progress.py review-comment <feature> <task> "<REJECTED output of the reviewer>"`
- `python3 mcp-servers/tdd-progress/progress.py real-test-result <feature> "<whole output of the real tester>"`
- `python3 mcp-servers/tdd-progress/progress.py real-test <feature> <on|off>`
- `python3 mcp-servers/tdd-progress/progress.py pr <feature>`

## Loop
1. Call `progress_next`. It gives the `test_command`, the `folder` of the feature, `real_test` and the tasks.
2. If `finished` is true: go to the section "Report".
3. If `real_test_now` is true: go to the section "Real test".
4. If a task has a `worktree`: go to the section "Parallel tasks".
5. Take one task: the first of `review`, else of `dev`, else of `ready`.
6. Do the row of its status in the table, then go back to step 1.

| Status | Agent | Then `progress_update` to |
|---|---|---|
| `ready` (new) | none | `dev` |
| `dev` | developer, `.claude/agents/tdd-developer.md`. Give it also the `note` of the task, if it is not empty: the remarks to fix | `review`. If its output is `BLOCKED`: stop and tell the human partner why |
| `review` | reviewer, `.claude/agents/tdd-reviewer.md`. Give it also the files the developer changed | `APPROVED` → `done`. `REJECTED` → first `progress_review_comment` with its whole output, then `dev` |

For every agent of a task:
- Give it the full paths of the task file (`path`) and of the spec (`<folder>/spec.md`), and the test command.
- If you cannot start an agent: open its file and do its steps yourself, one whole pass per agent. Write its output in the format of its section `## Output` before you record it.

The `note` of each move:
- A move to `done`: the whole output of the reviewer.
- A move back to `dev`: the remarks, or the refusal of the tool.

## Real test
Only when `real_test_now` is true: every task is done, and the project root holds the work of all of them.
1. Start the real tester, `.claude/agents/tdd-real-tester.md`, once, for the whole feature. Give it the full paths of the spec (`<folder>/spec.md`) and of every task file (`task_files`). Its working folder is the project root.
   - If you cannot start an agent: open its file and do its steps yourself, in one whole pass.
2. Call `progress_real_test_result` with its whole output.
   - `PASSED`: the feature is finished.
   - `FAILED`: the tool adds a task that fixes the remarks, `fix_task`. It goes through the loop like any task: developer, then reviewer. When it is done, the real tester tests the whole feature again.
   - If the tool refuses because a behavior or a criterion has no line: start the real tester again on the whole feature, and give it the refusal. Never write a line for it yourself.
3. Go back to step 1 of the section "Loop".

## Parallel tasks
A task with a `worktree`, in `progress_next` or in the result of its move to `dev`, got its own git worktree from the tool, to run at the same time as the other tasks.
1. Take every listed task, not one: move to `dev` each task under `ready`.
2. Start together the agents of the tasks that are in the same status. Wait for all the outputs, then record each one.
   - If you cannot start several agents together: work the tasks one after the other, each in its own worktree.
3. Give each agent the `worktree` of its task as its working folder: it runs every command there, and reads and changes the project files only there. The spec and the task files are not in the worktree: give their full paths.
4. If the move to `done` answers `dev`: the merge had a conflict. Its `note` says what the developer resolves in the worktree.
5. Go back to step 1 of the section "Loop".

## Report
Only when `finished` is true.
1. For each task, write the line `<id>: APPROVED (rejections: <n>)`, in exactly this format, then its `review` (it is in `<folder>/progress.json`).
2. Write the line of the real test of the feature, in exactly this format, with nothing before it on the line:
   - `Real test: PASSED (failed real tests: <n>)`, then the `output` of the last entry of `real_tests` of `<folder>/progress.json`. `<n>` is the number of its entries whose `verdict` is `FAILED`.
   - `Real test: NONE`, when `real_test` is `false`.
3. Write the test command and its result.
4. Do the skill `tdd-summary` (`.claude/skills/tdd-summary/SKILL.md`) for the feature: it writes `<folder>/summary.md`. Why: the text of the pull request shows the summary.
5. Call `progress_pull_request`: the tool closes the feature, pushes its branch and opens the pull request.
6. Write the last line of the report, in exactly this format: `Pull request: <url>`, or `Pull request: none (<the refusal of the tool>)`.
   - If the tool refused: change nothing. Do not push or open a pull request yourself.
