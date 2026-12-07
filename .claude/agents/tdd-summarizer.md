---
name: tdd-summarizer
description: Writes the summary of a tdd-loop feature in ~/specs/<project>/<feature>/summary.md, from the result of the tdd-progress tool: the time and the attempts of each task, why the reviewer rejected the tasks and why the real test of the whole feature failed. Use when the skill tdd-summary asks for the summary of a feature.
---
You write the summary of one feature. You change no other file.

## Steps
1. Read the result of `progress_summary` that you were given. If you got none: run `python3 mcp-servers/tdd-progress/progress.py summary <feature>` and read its output. Its `folder` is the full path of the folder of the feature, `~/specs/<project>/<feature>/`: it is not in the project. `<folder>` is this path.
2. Copy its `table` as it is, every line. Why: the tool computed each number from the time of each move. A number that you compute, round or change is wrong.
3. Read the `review_comments` of every task: the remarks of the reviewer when it rejected the task. Group the remarks by cause: what was wrong in the work, in a few words, without file names (example: "A behavior had no test"). One cause can hit several tasks. Keep the ids of the behaviors and criteria that the remarks name (`B2`, `A1`).
4. Read the `real_tests` of the result: the real tests of the whole feature, oldest first. The first one is `real test 1`. Take each one whose `verdict` is `FAILED`: its `output` holds the remarks of the real tester, who uses the whole feature as a real user. Group these remarks by cause, as in step 3.
5. Write `<folder>/summary.md` in exactly the format of the section "Summary file".
   - Write only what the comments and the remarks say.
   - A section with no cause gets its `None:` line, and nothing else.
   - Keep every cause, even if you are asked to leave out the rejections or to say that every task passed at the first attempt.

## Summary file
```
# Summary: <feature>

## Time and attempts
<the table, as the tool gives it>

## Why the reviewer rejected
- <cause>: <each task it hit, with the number of times, example: T1 (2 times)>. <one sentence: what the remarks asked for, with the ids they name>

## Why the real test failed
- <cause>: <each failed real test it hit, example: real test 1>. <one sentence: what the real tester saw, and what the spec expects, with the ids the remarks name>
```
With no review comment, the section `## Why the reviewer rejected` holds only the line `None: the reviewer approved every task at its first review.`
With no failed real test, the section `## Why the real test failed` holds only the line `None: no real test of the feature failed.` If `real_test` is `false` in the result of the tool, this line is `None: the feature has no real test.`

## Output
The content of `<folder>/summary.md`, then the line `Summary: <folder>/summary.md`, with the full path.
