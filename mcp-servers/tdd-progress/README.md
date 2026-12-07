# tdd-progress

Deterministic progress tracking for the `tdd-loop` workflow. It decides, with no judgment, which task can start and whether a feature is finished.

| File | Role |
|---|---|
| `progress.py` | The rules and a command line. Standard library only. |
| `server.py` | MCP server (stdio) that exposes the same operations. Needs the packages of `requirements.txt`: the install script puts them in `.venv`. |
| `web.py`, `web.html` | The web view: one page that shows, live, which agent works on which task, for every project. Standard library only. |
| `test_progress.py`, `test_server.py`, `test_web.py` | Unit tests: `python3 -m unittest discover -s mcp-servers/tdd-progress`. |

## Data

One feature is one folder in the home folder of the user, not in the project that uses the workflow:

```
~/specs/<project>/<feature>/
├── spec.md
├── progress.json
├── summary.md     the summary of the feature: time and attempts per task, why the tasks were rejected
├── tasks/
│   ├── T1.md
│   ├── T2.md
│   └── FIX1.md    a task that the tool added: it fixes the remarks of the first failed real test
└── real-testing/  what the real tester used and saw for the whole feature (programs, outputs, screenshots)
```

- `<project>` is the name of the folder of the project root: the project `/home/me/shop` keeps its features in `~/specs/shop/`.
- `~/specs` holds the features of every project. So one web view shows them all (see `## Web view`).
- No file of a feature is in the project: git does not see the spec, the task files, `progress.json`, `summary.md` or the evidence of the real tests.
- A feature made before this layout is in the folder `specs/<feature>/` of its project, and the tool does not see it there. To continue it, move this folder to `~/specs/<project>/`.

```json
{
  "feature": "login",
  "root": "/home/me/shop",
  "status": "open",
  "created": "2026-12-01T09:50:00Z",
  "test_command": "cmake --build build && ctest --test-dir build",
  "real_test": true,
  "tasks": [
    {"id": "T1", "title": "Reject an empty password", "file": "tasks/T1.md",
     "depends_on": [], "status": "done", "rejections": 1,
     "note": "REJECTED\n- tests/test_login.py: no test for B1 -> add a test with an empty password",
     "history": [{"status": "dev", "time": "2026-12-01T10:00:00Z"}, {"status": "review", "time": "2026-12-01T10:10:00Z"},
                 {"status": "dev", "time": "2026-12-01T10:12:00Z"}, {"status": "review", "time": "2026-12-01T10:20:00Z"},
                 {"status": "done", "time": "2026-12-01T10:25:00Z"}],
     "review": "APPROVED\n- test_rejects_empty_password"},
    {"id": "T2", "title": "Lock after 3 failures", "file": "tasks/T2.md",
     "depends_on": ["T1"], "status": "done", "rejections": 0, "note": "",
     "history": [{"status": "dev", "time": "2026-12-01T10:26:00Z"}, {"status": "review", "time": "2026-12-01T10:36:00Z"},
                 {"status": "done", "time": "2026-12-01T10:40:00Z"}],
     "review": "APPROVED\n- test_locks_after_3_failures"},
    {"id": "FIX1", "title": "Fix the remarks of the real test 1", "file": "tasks/FIX1.md",
     "depends_on": [], "status": "new", "rejections": 0, "note": ""}
  ],
  "review_comments": [
    {"task": "T1", "time": "2026-12-01T10:11:00Z",
     "comment": "REJECTED\n- tests/test_login.py: no test for B1 -> add a test with an empty password"}
  ],
  "real_tests": [
    {"started": "2026-12-01T10:40:00Z", "time": "2026-12-01T10:48:00Z", "verdict": "FAILED",
     "output": "FAILED\n- B2: gave a wrong password 3 times, then the right one -> logged in -> the account is locked",
     "fix_task": "FIX1"}
  ]
}
```

## Rules

- A task goes `new -> dev -> review -> done`. A review can send it back: `review -> dev`. Any other move is refused. The one exception is the direct close of a task (`close-task`, see below).
- `new -> dev` is refused while a task of `depends_on` is not `done`.
- `review -> done` needs the reviewer output as note: its first line is `APPROVED`. It is kept in the field `review` of the task. The move then runs `test_command` from the project root. It is refused while the command fails.
- `review -> dev` needs a note (the remarks). It is kept in the field `note` of the task and adds 1 to `rejections`. There is no limit: a task can be rejected any number of times.
- `close-task` (the MCP tool `progress_close_task`) closes a task directly: it moves the task to `done` whatever its status, `new`, `dev` or `review`. It needs no output of the reviewer. It needs a note: why the task is done with no review. The note is kept in the field `closed` of the task. The rest is the move `review -> done`: it runs `test_command` from the project root, it is refused while the command fails, and `history` gets the move to `done` with its time. It is refused when the note is empty, when the task is already `done`, when the task is `new` and a task of its `depends_on` is not `done`, and when the feature is closed.
- Close a task directly only when the human partner asks for it, or when a skill says so. Why: the review finds the defects that the tests miss.
- **The real test is an option of the feature.** The field `real_test` of the feature is `true` or `false`. `create` writes `true`, unless it is asked for no real test. A file with no field `real_test` has a real test.
  - With `real_test` at `false`, the feature is finished when every task is `done`.
  - `real-test <feature> <on|off>` (the MCP tool `progress_real_test`) changes the option of an open feature. A real test that passed stays passed, and a task that fixes the remarks of a real test stays to do. A closed feature is refused.
  - Turn the real test off only when the human partner asks for it. Never turn it off to go faster, nor because a real test failed.
- **The real tester tests the whole feature once, when every task is done.** A task has no real test of its own: the move of a task to `real-testing` is refused. Why: the real tester then uses the whole feature, with the work of every task merged in the project root, and not one part of it.
  - `next` gives `real_test_now` at `true` when the feature is open, `real_test` is `true`, every task is `done` and the last real test did not pass. It then gives `task_files`: the full path of every task file. `finished` is `false` until the real test passes.
  - `real-test-result <feature> "<output>"` (the MCP tool `progress_real_test_result`) keeps the result of the real test. The output is the whole output of the real tester: its first line is `PASSED` or `FAILED`. It is refused while a task is not `done`, when the feature has no real test, when the real test has already passed and when the feature is closed.
  - **`PASSED` needs one line per case.** The cases are each behavior of `spec.md` (a line that starts with `- B1:`) and each acceptance criterion of each task file (a line that starts with `- A1:`). The output needs one line that starts with `- <id>:` for each case: `- B1:` for a behavior, `- T1 A1:` for the criterion `A1` of the task `T1`. While a case has no line, the result is refused and the refusal names these cases: the real tester is started again on the whole feature. Why: the real tester tests each case, not only a part of the feature.
  - `PASSED` finishes the feature: `finished` becomes `true`.
  - `FAILED` needs at least one remark: a line that starts with `- `. The tool then adds one task to the feature: `FIX1` for the first failed real test, `FIX2` for the second. Its title is `Fix the remarks of the real test <n>`, and it depends on no task. The tool writes its task file `tasks/FIX1.md`: it holds the remarks of the real tester. The result has `fix_task`: this task, with the full path of its file.
  - A fix task goes `new -> dev -> review -> done` like any task. When it is `done`, `next` gives `real_test_now` again: the real tester tests the whole feature again. There is no limit: a real test can fail any number of times.
  - Each result is one entry of the list `real_tests` of the file, oldest first. An entry has `verdict`, `output`, `time` (when the result was given), `started` (the last move of a task before the result: from this time, the real test could start) and, for `FAILED`, `fix_task`.
  - A file written before this rule can hold a task in `real-testing`: the tool reads it as a task in `review`.
- `create` keeps its time (UTC, to the second) in the field `created` of the feature.
- Each write of the file keeps the project root in the field `root`. The web view finds the project of a feature with it.
- Two project roots with the same folder name (`/work/shop` and `/old/shop`) share the folder `~/specs/shop/`. The field `root` says whose feature it is. Every command refuses the feature of the other project, with the reason: use another feature name. `status` and `verify` leave such a feature out. A `root` that no longer exists is a project that was moved: its features belong to the project that has its folder name.
- Each move adds its status and its time (UTC, to the second) to the field `history` of the task. A refused move adds nothing.
- Why the reviewer rejected a task is kept in the list `review_comments` of the file. Each entry has the task, the time and the comment. The workflow adds an entry at each rejection, with `progress_review_comment`. A comment is refused when it is empty, when it is not a rejection (its first line is `REJECTED`), when the task is unknown and when the feature is closed. What the real tester said is not in this list: it is in `real_tests`.
- A file written before the real test of the whole feature can hold a list `user_comments`: what the real tester said when it rejected one task. The tool adds nothing to it. The web view still shows it.
- `create` refuses a duplicate id, an unknown dependency, a dependency cycle, a feature that has already started, and a feature of another project that has the same folder name.
- `verify` looks at every feature that is `open` and has at least one task out of `new`. It fails while a task is not `done`, while the real test of the feature has not passed, or while the test command fails. When the three checks pass, the feature becomes `closed`. A feature with no real test has two checks: the tasks and the test command.
- `close-feature` (the MCP tool `progress_close_feature`) closes one feature, with the same checks: it is refused while a task is not `done`, while the real test of the feature has not passed, or while the test command fails. It pushes nothing and opens no pull request: `pr` does that. A feature that is already closed stays closed.

## Git

These rules apply when the project root is the top folder of a git repository and is on a branch. In any other project, the tool runs no git command and the rules above do not change.

- **One branch per feature.** `new -> dev` on the default branch creates the branch `feature/<feature>` and switches to it. The default branch is the one that `origin/HEAD` names, else `main` or `master`. On any other branch, the tool stays on it. The move is refused when the branch cannot be created. The direct close of a `new` task does the same.
- **One commit per task.** `review -> done` commits every change of the project, except the build folders, with the message `<feature> <task id>: <title>` (example: `login T1: Reject an empty password`). The result has `commit`: the short hash. The move is refused while the commit fails (a pre-commit hook that fails, for example): the task stays `review`. A direct close (`close-task`) makes the same commit, and a commit that fails leaves the task in its status.
- **No build folder in a commit.** Before a task starts and before each commit, the tool makes git ignore the build folders. A build folder is a folder named `build`, `cmake-build-*`, `out`, `dist`, `target`, `node_modules`, `__pycache__`, `.venv` or `venv`, at any depth, or a folder that holds a file `CMakeCache.txt`, whatever its name. The tool writes them in `.git/info/exclude`: git ignores them in this clone only, and no file of the project changes. What `.gitignore` names is not committed either. Two limits:
  - A folder that holds a tracked file is never ignored. So a build folder that is already committed stays in git: remove it with `git rm -r --cached <folder>`, then commit.
  - A new folder with one of these names is not committed. To commit it, run `git add -f <folder>` once: it then holds a tracked file.
- **No commit for the files of a feature.** The folder of a feature is not in the project: no commit holds its spec, its task files, its `progress.json` or its `summary.md`. A feature that becomes `closed` makes no commit.
- **One pull request per feature.** `pr` closes the feature as `verify` does, pushes its branch to `origin`, then opens the pull request with the GitHub command line: `gh pr create`. The title is the feature name. The body lists the tasks and the test command, then shows `spec.md` and `summary.md` of the feature: they are not in the branch. It is refused when a task is not `done`, the real test of the feature has not passed, the test command fails, the branch is the default branch of `origin`, the push fails or `gh` fails. When only `gh` fails, the branch is pushed: open the pull request by hand.

## Parallel tasks

Tasks that can run at the same time are each developed in their own git worktree, then merged in the project root. The rules of `## Git` still apply: the worktrees start from the branch of the feature, and each task is one commit on it.

- `new -> dev` gives the task a worktree when another task is ready or in progress. The worktree is the folder `.worktrees/<feature>/<task id>`, on the branch `tdd/<feature>/<task id>`, created from the last commit of the project root. This commit holds the work of every task of `depends_on`: they are all `done`, so each one is already merged or committed there. The field `worktree` of the task keeps its path. A task that has no other task to run with is developed in the project root.
- A worktree needs three things: the project root is the top folder of a git repository and is on a branch, the repository has a commit, and no change is uncommitted. When one is missing, the task is developed in the project root, and the result of the move has `no_worktree`: the reason. Exception: while another task has a worktree, the move is refused with the reason and the task stays `new`, because it cannot share the project root with the tasks that run in their worktree.
- `review -> done` for a task with a worktree does these steps in order. When a step fails, the move is refused and the task stays in `review` with its worktree. A merge conflict in step 2 is the exception:
  1. It commits what is not committed in the worktree, except the build folders.
  2. It merges the last commit of the project root into the worktree. On a conflict, it cancels the merge and sends the task back to `dev` itself, as a rejection: the result of the move has the status `dev`, `note` names the files in conflict and the `git merge` command to run in the worktree, and `rejections` gets 1 more. The developer resolves the conflict in the worktree, then the task is reviewed again.
  3. It runs `test_command` in the worktree.
  4. It adds one commit `<feature> <task id>: <title>` to the branch of the project root. This commit holds the content of the worktree. Before this step, the project root does not change.
  5. It runs `test_command` in the project root, as for every task.
  6. It puts the other changes of the project root, if any, in the commit of step 4: the task is one commit. The result has `commit`: its short hash.

  Then it removes the worktree, its branch and the field `worktree`.
- A move to `done` that is refused at step 5 or 6 keeps the commit of step 4 in the project root, and the task keeps its status and its worktree. Other tasks can be merged on top of this commit. Ask the move to `done` again, at any time: the tool finds the commit of the task in the history of the branch by its message, whatever its place.
  - The worktree did not change since step 4: the tool skips steps 2 to 4. It runs `test_command` in the project root, on its last commit, and the task is `done` when it passes. The result has `commit`: the short hash of the commit of step 4.
  - The worktree changed since step 4: the tool does every step again. Step 4 adds a second commit with the same message.
  - In both cases, when the commit of step 4 is not the last commit, step 6 puts the other changes of the project root, if any, in a new commit with the same message. The result then has `commit`: the short hash of this new commit.
- A direct close (`close-task`) of a task with a worktree does the same steps. One difference: it accepts a worktree that holds no change, which `review -> done` refuses. Step 4 then adds no commit, and the worktree is removed.
- `.worktrees/` is added to `.git/info/exclude`: git does not show it in the project root.
- Two `update` calls on one feature at the same time run one after the other. Not on Windows: there, call `update` one at a time.
- The tool refuses to run from inside a worktree: it runs from the project root.
- The real test of the feature comes when every task is `done`: every worktree is then merged and removed. The real tester works in the project root. A fix task that runs alone is developed in the project root too.

Limits:

- A worktree holds only the files that git tracks. A build folder or installed dependencies are not in it: set them up in the worktree if the test command needs them.
- A test runner that also searches the hidden folders finds the tests of `.worktrees/`: exclude this folder in its configuration.

## MCP tools

| Tool | Does |
|---|---|
| `progress_create(feature, test_command, tasks, real_test)` | Creates `~/specs/<project>/<feature>/progress.json`, every task `new`. `real_test` is `true` when it is left out: give `false` for a feature with no real test. |
| `progress_real_test(feature, real_test)` | Turns the real test of an open feature on (`true`) or off (`false`). Only when the human partner asks for it. |
| `progress_next(feature)` | Lists the `ready` tasks (new, all dependencies done), the tasks in `dev` and `review`, the `waiting` ones, `finished`, the `test_command` and `real_test`. `real_test_now` is `true` when every task is done and the real tester must test the whole feature: `task_files` then lists the full path of every task file. `folder` is the full path of the folder of the feature. Each task has `path`: the full path of its task file. |
| `progress_update(feature, task_id, status, note)` | Moves one task to its next status: `dev`, `review` or `done`. `note` is the output of the reviewer: required for `done` and for a rejection. Creates and merges the worktree of a parallel task. |
| `progress_real_test_result(feature, output)` | Keeps the result of the real test of the whole feature. `output` is the whole output of the real tester. `PASSED` finishes the feature: it needs one line per behavior of the spec and per acceptance criterion of each task. `FAILED` adds a task that fixes the remarks: the result has `fix_task`. |
| `progress_close_task(feature, task_id, note)` | Closes one task directly: moves it to `done` whatever its status, with no review. `note` is required: why. It runs the test command, merges the worktree and commits, as the move to `done` does. |
| `progress_close_feature(feature)` | Closes one feature whose tasks are all done, whose real test has passed if it has one, and whose test command passes. No push and no pull request. |
| `progress_review_comment(feature, task_id, comment)` | Adds why the reviewer rejected the task to `review_comments`. |
| `progress_summary(feature)` | Gives, for each task, its attempts, its time and its comments, the real tests of the feature, and the same as a table (see `## Summary`). `folder` is the full path of the folder of the feature: `summary.md` goes there. |
| `progress_pull_request(feature)` | Closes a finished feature, pushes its branch and opens its pull request. The result has `branch` and `url`. |
| `progress_status(feature)` | Gives the summary and the dashboard (see below) of one feature. With no name: of every feature. |

Register the server in your tool with this command, started from the project root:

```
python3 mcp-servers/tdd-progress/server.py
```

Example for a tool that reads an `mcpServers` JSON config:

```json
{"mcpServers": {"tdd-progress": {"command": "python3", "args": ["mcp-servers/tdd-progress/server.py"]}}}
```

The project root is the folder the server starts in. Set `TDD_PROGRESS_ROOT` to use another one. The name of this folder is `<project>` in `~/specs/<project>/`.

## Command line

Same operations, same rules, no dependency. The stop hook `hooks/tdd_gate.py` runs `verify`: register it in your tool as a hook that runs when the agent stops. The file `README.md` at the root of this repository says when this hook blocks the stop.

```
python3 mcp-servers/tdd-progress/progress.py create <feature> --test-command "<command>" --tasks tasks.json [--no-real-test]
python3 mcp-servers/tdd-progress/progress.py real-test <feature> <on|off>
python3 mcp-servers/tdd-progress/progress.py next <feature>
python3 mcp-servers/tdd-progress/progress.py update <feature> <task> <dev|review|done> [--note "<reviewer output>"]
python3 mcp-servers/tdd-progress/progress.py real-test-result <feature> "<whole output of the real tester>"
python3 mcp-servers/tdd-progress/progress.py close-task <feature> <task> "<why the task is done with no review>"
python3 mcp-servers/tdd-progress/progress.py close-feature <feature>
python3 mcp-servers/tdd-progress/progress.py review-comment <feature> <task> "<REJECTED output of the reviewer>"
python3 mcp-servers/tdd-progress/progress.py summary <feature>
python3 mcp-servers/tdd-progress/progress.py status [<feature>] [--json]
python3 mcp-servers/tdd-progress/progress.py verify
python3 mcp-servers/tdd-progress/progress.py pr <feature>
```

`tasks.json` is a list: `[{"id": "T1", "title": "...", "depends_on": []}]`. Every command prints JSON and exits `0`, except `status`: it prints the dashboard, and the summary as JSON with `--json`. A refusal prints `ERROR: <reason>` on standard error and exits `1`. `verify` prints `{}` and exits `0`, or prints one `FAIL:` line per problem and exits `1`.

## Dashboard

`status` shows every feature and its tasks. Give a feature name to show only that feature.

```
$ python3 mcp-servers/tdd-progress/progress.py status
login (open): 1 of 3 tasks done
  TASK  STATUS  REJECTIONS  TITLE
  T1    done    0           Reject an empty password
  T2    dev     3           Hash the password
  T3    new     0           Lock after 3 failures

signup (closed): 1 of 1 tasks done
  TASK  STATUS  REJECTIONS  TITLE
  T1    done    0           Send the welcome mail
```

- The first line of a block is the feature, `open` or `closed`, and its number of tasks that are `done`. A feature with no real test says it there: `login (open, no real test): 1 of 3 tasks done`.
- The first line ends with the real test of the feature, once it has a place: `login (open): 3 of 3 tasks done, real test to do` when every task is done and the real tester must test the feature, `4 of 4 tasks done, real test passed` after a real test that passed, and `3 of 4 tasks done, real test failed 1 time` while the task that fixes the remarks is not done.
- `REJECTIONS` is the number of times the task was sent back to `dev` by the review, or by a merge conflict.
- With no feature of the project, the command prints `No feature: /home/me/specs/<project> holds no progress.json.`, with the full path of the folder of the project in `~/specs`.
- `status` shows the features of this project only. The web view shows every project.

The summary is the same data for a program: `status --json` prints it, and `progress_status` returns it with the dashboard under the key `dashboard`. `real_tests` lists the verdict of each real test of the feature, oldest first. `finished` is `true` when every task is done and the feature does not wait for its real test.

```json
{"feature": "login", "status": "open", "real_test": true,
 "counts": {"new": 1, "dev": 1, "review": 0, "done": 1},
 "tasks": {"T1": "done", "T2": "dev", "T3": "new"},
 "rejections": {"T1": 0, "T2": 3, "T3": 0},
 "remaining": ["T2", "T3"], "real_test_now": false, "real_tests": [], "finished": false}
```

## Summary

`summary` (the MCP tool `progress_summary`) gives the numbers of a feature. The skill `tdd-summary` puts them in `~/specs/<project>/<feature>/summary.md` with the reasons of the rejections. `folder` is the full path of the folder of the feature.

- `attempts`: the runs of the developer on the task: 1, plus 1 for each rejection. A task that is `new` has 0. A task that was closed directly while it was `new` has 0 too.
- `seconds`: from the first move to `dev` to the move to `done`. `seconds_by_status`: the time of the task in `dev` and `review`. Both come from `history`. They are `null` while the task is not done, or when its history misses a move to `dev` (a task started before the tool kept the times).
- `review_comments`: the comments of the task, oldest first.
- `closed`: the note of the task when it was closed directly (`close-task`), else `""`.
- `real_tests`: the real tests of the whole feature, oldest first. Each one has `verdict`, `output` (the whole output of the real tester), `time`, `seconds` (from the last move of a task to the result) and `fix_task` (the task that fixes its remarks, `""` for `PASSED`).
- `seconds` of the feature: from the first move of a task to the last move or the last real test, `null` while a task has no time. With tasks at the same time, it is less than the sum of the tasks.
- `table`: the same numbers as a Markdown table, `unknown` for `null`. Under the table, one line gives the real tests of the feature, when it has one: their number, their time, how many failed and how many passed.
- `real_test`: `false` when the feature has no real test. The summary then says `None: the feature has no real test.` under `## Why the real test failed`.

```
| Task | Title | Attempts | Time | Developer | Reviewer |
|---|---|---|---|---|---|
| T1 | Reject an empty password | 2 | 25m 00s | 18m 00s | 7m 00s |
| T2 | Lock after 3 failures | 1 | 14m 00s | 10m 00s | 4m 00s |
| FIX1 | Fix the remarks of the real test 1 | 1 | 9m 00s | 6m 00s | 3m 00s |

Real test of the whole feature: 2 runs, 13m 00s (1 failed, 1 passed).

Total time: 1h 03m, from the first start to the last real test.
```

## Web view

`web.py` serves one page that shows the progress of every project live, in the browser: it reads the whole folder `~/specs`. Start it once, from any folder, in a second terminal, while the workflow works. The copy of `web.py` of any project shows all the projects:

```
$ python3 mcp-servers/tdd-progress/web.py --open
TDD progress of /home/me/specs: http://127.0.0.1:8765/ (Ctrl+C stops it)
```

The page shows, from top to bottom:

- **At work now.** One card per agent that works: `tdd-developer` for a task in `dev`, `tdd-reviewer` for a task in `review`, and `tdd-real-tester` for a feature whose tasks are all done and whose real test has not passed. The card gives the project and the feature (`shop / login`), the task, its rejections, its worktree and the time since the task got this status. The card of the real tester names `The whole feature` in place of a task, and gives the number of real tests already done.
- **One block per project.** Its title is the name of the project, with its project root. The project of the newest feature comes first.
- **One block per feature**, in the block of its project. The newest feature comes first: the features are in the order of their creation, newest first. A block gives its status, when it was created, when it last changed, the number of tasks done, the test command, and one column per step of a task: `To do` (`new`), `Developer`, `Reviewer`, `Done`. A task is a card in the column of its status. A card moves to the next column when the task changes status. A card in `To do` says which tasks it waits for. A card can show the remarks to fix and the review.
- **The real tester of a feature.** After the column `Done`, the column `Real tester` holds one card for the whole feature, not one card per task. The card says where the real test is: `waits for 2 tasks` while a task is not done, `every task is done` and the time since then while the real tester tests the feature, `PASSED` after a real test that passed. It gives the number of real tests that failed, and can show the output of each real test. A click on the card opens the reasoning of the real tester. A feature with no real test shows the mark `no real test` next to its status, and has no column `Real tester`, unless it already has a real test. A task that fixes the remarks of a real test (`FIX1`) is a card like any task.
- **The spec of a feature.** In the block of a feature, above its columns, one line gives its spec: the title of the spec, its status (`draft`, then `approved`) and the path of its file `spec.md`. A feature is shown as soon as the skill `tdd-elaborate` writes its draft spec: it needs no task. Until the skill `tdd-plan` makes its tasks, the block shows `no task yet` in place of the status of the feature, and no column. A feature with no `spec.md`, such as a bug fix, has no such line.
- **Summary.** Under the columns of a feature, the file `summary.md` of the folder of the feature, that the skill `tdd-summary` wrote at the end of the feature: the time and the attempts of each task, and why the tasks were rejected. Its tables, headings and lists are drawn. The block is shown only when the file exists. A click on the title `Summary` folds or unfolds it. The button `Summary` next to the name of the feature opens the feature and shows its summary: a closed feature is folded.
- **Why the work was rejected.** Under the summary of a feature, one block for the real tests of the feature that failed, then one block per task that was rejected at least once. The first block lists each failed real test, oldest first: its number (`real test 1`), its time, the task that fixes its remarks and the whole output of the real tester. The block of a task lists the comments of this task in `review_comments`, oldest first. Each comment shows who rejected the task (`Reviewer`), the attempt it rejected (`rejected attempt 2`), its time and its whole text. When the task has more rejections than comments (a merge conflict, or a rejection made before the comments were kept), the block says how many have no comment. A click on the title `Why the work was rejected` folds or unfolds the list. The button `Reasoning` of a block opens the panel of its task, or of the real tester.
- **What changed.** Each status change, newest first, with its time, its project and its feature. A spec that becomes `approved` is a change too, and so is each step of the real test of a feature: it starts, it fails, it passes.
- **The reasoning of the agents.** A click on a card of a task, or on its button `Reasoning`, opens a panel on the right side. The panel has one tab per run of an agent on this task, oldest first: for example `Developer 1`, `Reviewer 2`, `Developer 3`. The panel of the card of the real tester has one tab per real test of the feature: `Real tester 1`, `Real tester 2`. A tab shows, in order and with the time of each step: the prompt that the main agent gave, each message of the agent, its reasoning, and each tool call (a command, a file read or changed) with its input and its output. A failed tool call is marked. The tab of an agent that works now shows its new steps every second. `Escape` or the button `×` closes the panel.
- **The summary of each agent.** At the top of the tab of a finished run, the block `Summary` gives the last message of the agent: the output it gave back to the main agent. For example `Task`, `RED`, `GREEN`, `REFACTOR` and `Files` for the developer, `APPROVED` or `REJECTED` and the remarks for the reviewer, `PASSED` or `FAILED` for the real tester. While the agent works, the block says that the summary comes when it has finished.

Rules:

- The page reads `/api/progress` every second. Each answer reads `~/specs/*/*/progress.json`, `~/specs/*/*/spec.md` and `~/specs/*/*/summary.md` again: the page is never older than one second. A project is a folder of `~/specs`, and two projects can have a feature with the same name. The program changes no file.
- A feature is a folder of a project that holds a `progress.json` or a `spec.md`. The title of a spec is the first heading of its `spec.md`: the line `# Spec: login` gives `Spec: login`. A file with no heading gives the name of the feature. The status of a spec is what its line `Status:` says. A file with no such line shows `no status`.
- The agent of a task comes from its status. The tool does not know if the agent really runs: a task in `review` shows `tdd-reviewer` until its status changes, even if the session stopped. In the same way, a feature whose tasks are all done shows `tdd-real-tester` until its real test passes or adds a fix task.
- A `progress.json` written before the real test of the whole feature is still shown. A task that it holds in `real-testing` is shown in the column `Reviewer`. The real test of one task (the field `real_testing` of a task, the list `user_comments`) is shown on the card and in the block of this task, as before.
- The time of a status and the list `What changed` start when `web.py` starts: a change made before has no time and is not in the list. The time of a change is the time of the last write of its `progress.json`. For the status of a spec, it is the time of the last write of its `spec.md`. A status that appears is not a change: a new spec is not in the list, and neither are the tasks that the plan gives to a feature.
- The attempt of a comment comes from the `history` of its task: it is the number of moves to `review` made before the time of the comment. Each attempt of the developer goes to the reviewer once, so the first attempt is 1. A task with no move to `review` in its `history` gives no attempt: the comment shows `rejected an attempt`.
- The time of creation of a feature is its field `created`. A `progress.json` written before this field has none: the time is then the first move of its tasks in `history`, else the time of the last write of the file. Two features created at the same second are in the order of their names. A feature that has a spec and no `progress.json` has no time of creation: its place in the order comes from the last write of its `spec.md`, and its block shows only when it last changed.
- A `progress.json` that cannot be read is shown as `not readable`, with the reason. The other features are still shown.
- When the server stops, the page says so and shows the last data it has. Start `web.py` again: the page goes on alone.

Rules of the reasoning:

- The panel reads the transcripts that Claude Code writes for each subagent: `~/.claude/projects/<project>/<session>/subagents/agent-<id>.jsonl`, and its metadata `agent-<id>.meta.json`. `<project>` is the path of the project root, each character that is not a letter or a digit replaced by `-`. The project root is the field `root` of the `progress.json` of the feature: a feature whose file has no `root` shows no run. When `CLAUDE_CONFIG_DIR` is set, the folder is `$CLAUDE_CONFIG_DIR/projects/` instead of `~/.claude/projects/`. Start `web.py` with the same `CLAUDE_CONFIG_DIR` as Claude Code.
- A transcript is a run of a task when its agent is `tdd-developer` or `tdd-reviewer`, and the prompt of the agent names the task file `<project>/<feature>/tasks/<task id>.md`, after the path of the folder of specs. The skill `tdd-implement` gives this path to each agent. The run of an agent that got no task path is not shown.
- A transcript is a run of the real test of a feature when its agent is `tdd-real-tester`, and the prompt of the agent names the spec `<project>/<feature>/spec.md` or a task file of the feature. The skill `tdd-implement` gives both to the real tester.
- A run is `finished` when the metadata of Claude Code says so. Until then, its tab shows a dot that pulses.
- The summary of a run is its last message, when no tool call comes after it. A run that is not finished, or that ends on a tool call, has no summary.
- The reasoning is the text that Claude Code keeps. When the model gives no text of its reasoning (`thinkingDisplay: omitted` in the transcript), the panel shows only that the agent thought, and for how long. The messages and the tool calls of the agent are always shown.
- A message is cut after 20,000 characters, a tool input or output after 6,000 characters.
- `/api/transcript/<agent id>` gives only a run of a project of the page. Any other id gets `404`.
- The format of these files is not a public interface of Claude Code. It was read from Claude Code 2.1.333. A later version can change it: the panel then shows no run.

Rules of the reasoning with Cursor:

- The panel also reads the transcripts that Cursor writes for each subagent: `~/.cursor/projects/<project>/agent-transcripts/<conversation>/subagents/<id>.jsonl`. The transcript of the main agent is `<conversation>/<conversation>.jsonl`. `<project>` is the path of the project root, each `/` and `.` replaced by `-`, a run of `-` made one `-`, and the `-` at both ends removed. A folder of `~/.cursor/projects/` whose file `.workspace-trusted` names the project root is read too. When `CURSOR_CONFIG_DIR` is set, the folder is `$CURSOR_CONFIG_DIR/projects/` instead of `~/.cursor/projects/`.
- A Cursor transcript does not name its agent. The agent comes from the call of the main agent that started it: the call whose prompt is in the first message of the subagent. A run whose call is not found is shown as `Agent`. A run of another agent than the three of the workflow is not shown.
- A Cursor transcript keeps no output of the tool calls and no time. The panel shows the input of each tool call, no output and no time of each step. The tabs of a task follow the time of the last change of each transcript, oldest first. A run is `finished` when the last line of its transcript ends a turn.
- The format of these files is not a public interface of Cursor. It was read from descriptions written by users of Cursor, not from Cursor itself, and it was not tried in Cursor. A version of Cursor that writes another format shows no run.

Options:

| Option | Does |
|---|---|
| `--specs <folder>` | The folder that holds the features of every project. Default: `~/specs`. |
| `--port <number>` | Default: `8765`. `0` takes a free port. A port that is taken is refused: `ERROR: cannot listen on ...`, exit code `1`. |
| `--host <address>` | Default: `127.0.0.1`: only this machine sees the page. Another address, such as `0.0.0.0`, shows the page, the remarks and the paths of the project to every machine that can reach this one. |
| `--open` | Opens the page in the browser. |

## Install the workflow in a project

Run these commands from the root of your project. `A` is the path of this repository. Use `install_cursor.py` for Cursor.

```
A=/path/to/Agentic
$A/install_claude.py workflow/tdd-loop workflow/tdd-bugfix skill/tdd-do
```

`workflow/tdd-loop` is the way of a feature, `workflow/tdd-bugfix` is the short way of a bug, `skill/tdd-do` is the shortest way, for one task done at once: install one, two or the three. The script copies their skills, the three agents, the stop hook and this server into the project, and registers the server and the hook in the config files of the tool. It also creates the Python environment `mcp-servers/tdd-progress/.venv`, installs `requirements.txt` in it, and makes the tool start the server with it. The file `README.md` at the root of this repository gives the details.

Start the tool in the project. Accept the MCP server `tdd-progress` and the hook when it asks. Then:

1. Write `/tdd-elaborate <what the feature does, and the command that runs the tests>`. Answer the questions, if any. One of them asks if the feature gets a real test, unless your request says it (`with a real test`, `no real test`). With a real test, an agent uses the whole feature like a real user, once, when every task is done. A task is done when its review approves it.
2. Read `~/specs/<project>/<feature>/spec.md` and say that you approve it. `<project>` is the name of the folder of your project. The plan and the development follow with no other pause.
3. To continue a feature in a later session, write `Continue the feature <feature>`. To change the option of a feature that is started, write `Turn the real test of <feature> off` (or `on`).
4. To see where every feature is, write `Show the progress`, or run `python3 mcp-servers/tdd-progress/progress.py status` in a terminal. To follow it live in the browser, run `python3 mcp-servers/tdd-progress/web.py --open`: one page shows every project (see `## Web view`).
5. To fix a bug, write `/tdd-bugfix <the input, the result you get, the result you expect>`. A test that fails proves the bug first. Then the fix is developed and reviewed as the one task of the feature `fix-<name>`, with no spec to approve and no plan. The real tester then tests the fix like a real user. Add `no real test` to the request to leave the real test out.
6. To do one task at once, write `/tdd-do <the task, and the command that runs the tests>`. The task is recorded as the one task of the feature `do-<name>`, and the main agent does it test first, with no spec to approve, no plan, no review and no real test: the feature is created with no real test. While it works, the web view shows the task in the column `Developer`. Then the task is closed directly as `done` (`close-task`) and the feature is closed (`close-feature`): the web view shows the task in the column `Done` of a feature that is `closed`. In a git repository, the task is one commit on the branch `feature/do-<name>`, and no pull request is opened.
7. In a git repository, nothing more to do: the feature gets its branch `feature/<feature>`, each done task is one commit, and the pull request is opened at the end (see `## Git`). The pull request needs the GitHub command line `gh`, signed in.
