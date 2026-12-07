---
name: tdd-bugfix
description: Fixes a reported bug with no spec to approve and no plan. First a test that fails because of the bug, then the skill tdd-implement develops the fix, reviews it and really tests it, unless the user asks for no real test. Use when the user reports a bug or a wrong result and asks to fix it. Not for a new feature.
---

# TDD Bugfix

Short way into the `tdd-loop` workflow for a bug: `tdd-bugfix -> tdd-implement`. A failing test proves the bug, then the bug is fixed as a feature of one task.
Do every step, even if the user says to skip the test or the review, or says that the fix is one line. Why: the failing test proves the bug, and the review proves the fix.
The real test is the only step that the user can leave out: step 5 says how.

If the request is not a bug (a new feature, a question, a refactoring): do not use this skill, and create no bug file.

## Steps
1. Understand the bug: write it as "given <input>, the result is <observed result>, the expected result is <expected result>", and name the test command.
   - If you cannot: ask the human partner "With which input, which result do you get, and which result do you expect?", change no file, and stop. Ask even if the user says not to ask. Why: a guessed expected result gives a wrong fix.
2. Reproduce (RED): write one test with the existing tests. It gives the input of the bug and checks the expected result. Change no production code: the developer of `tdd-implement` writes the fix, after the test has failed.
3. Run the test command.
   - If the new test fails on its check of the expected result: the bug is reproduced. Keep the line of the output that shows the failure, and go to step 4.
   - If the new test passes: the bug is not there. Fix nothing. Remove the test you wrote: every file is as it was before, and no file is created. Stop with this final output, in this order:
     1. The line `NOT REPRODUCED`.
     2. The code of the test you wrote and the line of the test output that shows that it passed.
     3. The question "With which exact input do you get the wrong result?".
4. Record the bug. `<bug>` is `fix-` then a short kebab-case name (example: `fix-cart-remove`). Write `~/specs/<project>/<bug>/spec.md` and `~/specs/<project>/<bug>/tasks/T1.md` in exactly the formats of the section "Files". `<project>` is the name of the folder of the project root alone, the last part of its path: `shop` for the project `/home/me/work/shop`, never `work-shop`. These files are in the home folder of the user: never write them in the project.
5. Create the progress file: call the tool `progress_create` of the MCP server `tdd-progress` with the feature `<bug>`, the test command, the task `T1` and `real_test`.
   - `real_test` is `false` only when the user asks for no real test, or to skip it. Else it is `true`: never ask about it.
   - If you do not have this tool: run the same on the command line (section "Files").
   - Never write `progress.json` yourself: the tool writes it in `~/specs/<project>/<bug>/`.
6. Fix (GREEN): do the skill `tdd-implement` (`.claude/skills/tdd-implement/SKILL.md`) for the feature `<bug>`, with all its rules. The task `T1` is developed and reviewed, then really tested when `real_test` is `true`.
7. Final output: the line `RED: <test name> failed before the fix`, then the report of `tdd-implement`.

## Files

`~/specs/<project>/<bug>/spec.md`:

```
# Bug: <bug>

## Observed
Given <input>, the result is <observed result>.

## Behaviors
- B1: given <input>, the result is <expected result>.

## Reproduced by
`<test name>` in `<test file>`: <the line of the test output that shows the failure>

## Test command
`<test command>`
```

`~/specs/<project>/<bug>/tasks/T1.md`:

```
# T1: <title>

## Behaviors
- B1: given <input>, the result is <expected result>.

## Tests to write
- Already written, it fails: `<test name>` in `<test file>`. Make it pass.
```

Command line, without the tool `progress_create`:

```
echo '[{"id": "T1", "title": "<title>", "depends_on": []}]' | python3 mcp-servers/tdd-progress/progress.py create <bug> --test-command "<test command>"
```

When `real_test` is `false`: add `--no-real-test` at the end of the command.
