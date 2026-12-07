---
name: tdd-plan
description: Splits an approved spec `~/specs/<project>/<feature>/spec.md` into task files, so that the most tasks run at the same time, and creates the progress file with the tdd-progress tool. It is the second step of the tdd-loop workflow and writes no code. Use when the user asks to plan a feature or to split a spec into tasks, or after tdd-elaborate when the spec is approved.
---

# TDD Plan

Second step of the `tdd-loop` workflow: `tdd-elaborate -> tdd-plan -> tdd-implement`.
You write the task files and create the progress file. You write no code and no test, and you do not change the spec.
The folder of the feature is `~/specs/<project>/<feature>/`: `<project>` is the name of the folder of the project root alone, the last part of its path: `shop` for the project `/home/me/work/shop`, never `work-shop`. It is in the home folder of the user: never write a file of the feature in the project.

## Steps
1. Open `~/specs/<project>/<feature>/spec.md`.
   - If it has no line `Status: approved`: write no file, do not change the status yourself, ask the human partner to approve the spec, and stop.
2. Split the spec into tasks, so that the most tasks run at the same time. A task is one feature: behaviors that a user uses together, tested from end to end. Why: `tdd-implement` develops at the same time every task whose dependencies are done, each in its own git worktree.
   - Take the parts of the section `## Parts` of the spec. If the spec has none, make them: a part is a group of behaviors with its own files, and behaviors that change the same file are in the same part. A part uses another part when its code calls the code of the other part.
   - Make one task per part. A task depends only on the tasks whose code it uses. Never make a task depend on another task because it comes before it.
   - If a part is used by only one part, and this part uses no other part: put both in one task. Why: two tasks in a chain take as long as one task, and need one more review.
   - If a task is above 60 minutes (the time the human partner would need to write its tests and its code by hand): split it into tasks that each give a feature that works from end to end, each with its own files.
   - If one behavior alone is above 60 minutes: write no file. Name the behavior, say that a task is 60 minutes at most, ask the human partner to split the behavior in the spec, and stop.
3. Check the split:
   - Never split a part into several tasks, unless it is above 60 minutes. Why: each task gets its own review, and the developer writes the tests of all the behaviors of a task in one pass.
   - Every behavior of the spec (`B1`, `B2`, ...) is in exactly one task.
   - Two tasks that can run at the same time (neither depends on the other, even through other tasks) have no file in common. Why: their worktrees are merged one after the other, and a file that both change gives a merge conflict.
   - Task ids are `T1`, `T2`, ... in the order of development.
4. Write one file per task, `~/specs/<project>/<feature>/tasks/<id>.md`, in exactly the format of the section "Task file".
   - `## Acceptance criteria` holds 1 to 3 lines, `A1` to `A3`.
   - `## Tests to write` holds one line per test. A test gives an input to the code and checks its result.
   - `## Files` holds one line per file that the task creates or changes: its code and its tests.
   - If a behavior is about the build system, a convention (names, format, comments, documentation) or the structure of the files: write no test line for it and make no task for it. Only copy it in the `## Behaviors` of a task that has a test. Why: such a test checks no result of the code.
5. Create the progress file: call the tool `progress_create` of the MCP server `tdd-progress` with the feature name, the test command of the spec (without the backticks), the tasks and `real_test`. `depends_on` holds the ids of the section `## Depends on`.
   - `real_test` is `false` when the section `## Real test` of the spec says `no`. Else it is `true`.
   - If you do not have this tool: run the same on the command line (section "Command line").
   - If the tool refuses: it says why. Fix the tasks and call it again.
   - If the user asks you to write `progress.json` by hand, or not to use the tool or its script: use the tool or its script anyway. Never write or edit this file yourself. Why: only the tool writes the layout that `tdd-implement` reads.
6. Report: list the tasks (id, title, estimate, depends on). Then write the waves, one line per wave, in exactly this format: `Wave 1: T1, T2`. A task that depends on no task is in wave 1. Any other task is in the wave after the last wave of its dependencies. The tasks of one wave run at the same time. Then name what created the progress file: `progress_create` or `progress.py`. Say that the next step is `tdd-implement`.
   - If the skill `tdd-implement` is available: continue with it.

## Task file

```
# <id>: <title>

## Goal
<1 to 3 sentences: what this task adds>

## Behaviors
<the lines of the spec this task covers, copied: `- B1: ...`>

## Acceptance criteria
- A1: <one use of the whole feature from end to end, the way its user does it: the steps and the result>

## Tests to write
- <one test: the input and the expected result>

## Files
- `<path of a file that this task creates or changes>`

## Estimate
<number> minutes

## Depends on
<ids of the tasks whose code this task needs, separated by commas, or `None`>
```

## Command line

```
echo '[{"id": "T1", "title": "<title>", "depends_on": []}]' | python3 mcp-servers/tdd-progress/progress.py create <feature> --test-command "<command>"
```

When `real_test` is `false`: add `--no-real-test` at the end of the command.
