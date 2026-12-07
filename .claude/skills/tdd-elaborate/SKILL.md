---
name: tdd-elaborate
description: Turns a feature request into the spec file `~/specs/<project>/<feature>/spec.md`, in the home folder, not in the project. It walks the design tree of the feature with the human partner in a loop of rounds: each round asks, in one batch of numbered questions, the decisions that the request and the project do not answer. It splits the behaviors into parts that change different files, so that their tasks run at the same time. It writes whether the feature has a real test. Then it gets the spec approved. It is the first step of the tdd-loop workflow and writes no code. Use when the user asks to elaborate, specify or start a new feature, or approves a draft spec.
---

# TDD Elaborate

First step of the `tdd-loop` workflow: `tdd-elaborate -> tdd-plan -> tdd-implement`.
You write only `~/specs/<project>/<feature>/spec.md`: no code and no test, even if the user asks to start coding. The code is written in the step `tdd-implement`.
`<project>` is the name of the folder of the project root alone, the last part of its path: `shop` for the project `/home/me/work/shop`, never `work-shop`. The spec is in the home folder of the user: never write it in the project. Why: one folder `~/specs` holds the features of every project.

- If the request is not a feature (a question, an explanation, a one-line fix): do not use this skill, and write no spec.
- If the human partner approves a draft spec: go to the section "Approval".

## Steps
1. List the design tree: every decision that the spec needs. The decisions are each behavior, as "given <input>, the result is <result>", the test command, and the real test: whether the feature has one.
2. Walk the tree in a loop of rounds: steps 3 to 7. A round asks only the decisions that the request and the project do not answer, all in one batch. So the human partner can get several batches, one after the other, or none when the request is clear. Why: an answer can open new decisions, so the tree grows while you walk it.
3. Take every open decision that depends on no other open decision.
4. Look for their answers in the request, then in the project: its code, its tests, its files. Example: the tests of the project give the test command, so you never ask it when the project has tests, in any round.
   - Take each answer you find, and do not ask it.
   - Only the request answers the real test, never the project. If the request does not say it: ask it in the first batch, with exactly the question and the two options of the section "Real test". Why: only the human partner knows if an agent can use the feature like a real user.
   - If you find every answer: go to step 6.
5. Ask the human partner the other decisions together, in the batch of this round: one multiple-choice question per decision, 2 to 4 options, the one you recommend first, marked `(recommended)`. Ask even if the user says not to ask or is in a hurry. Why: a guessed spec gives wrong tests.
   - Start each question with its number: `Q1: `, `Q2: `, and so on. The numbers go on from one batch to the next: if the last batch ended at `Q3`, the next batch starts at `Q4`.
   - If your session has a question tool (`AskUserQuestion` in Claude Code, `AskQuestion` in Cursor, `request_user_input` in Codex): ask with it, as many questions per call as the tool takes, and read the answers. The first option of each question ends with the text `(recommended)` there too, and no other option has this text.
   - Else: write only these questions, in this format, and stop. Write no file. When the human partner answers, go on at step 6.

     ```
     Q1: <question>
     a) <option> (recommended)
     b) <option>
     Q2: <question>
     a) <option> (recommended)
     b) <option>
     ```
6. Add to the tree the decisions that the answers open.
7. If a decision is still open: start the next round at step 3, with a new batch. Else: the loop ends.
8. Write the draft `~/specs/<project>/<feature>/spec.md` in exactly the format of the section "Spec". `<feature>` is the name the user gave, else a short kebab-case name you choose.
   - Write one behavior per line, that one test can check: what the feature does for its user.
   - The build system, a convention (names, format, comments, documentation) and the structure of the files (where a function, a class or a test is) are never a behavior. Write what the request says about them at the end of `## Goal`. Why: no test of the code can check them.
   - Split the behaviors into parts, so that the most parts can be developed at the same time. A part is a group of behaviors with its own files of code: no other part changes them. Why: `tdd-plan` makes the tasks from the parts, and the tasks of parts that do not use each other run at the same time.
   - Give each piece of the feature (a function, a class, a module) its own file. Put a piece in an existing file, or in the file of another piece, only when the request writes the name of this file for this piece, or when the piece cannot be anywhere else (a method of an existing class). Never take the file of a piece from the file of another piece, or from a word like "also". Else, the piece goes in a new file, named after the piece. A piece that two parts or more use is a part of its own.
   - `Code` names the files of the code of the part, not of its tests. `Uses` names the parts whose code the part calls, or `None`. Do not ask about the parts: the human partner sees them in the spec.
9. Give the full path of the spec, ask "Do you approve this spec?", and stop.

## Approval
Only the human partner approves.
1. In `~/specs/<project>/<feature>/spec.md`, replace the line `Status: draft` with `Status: approved`. Change no other line and no other file.
2. Say that the next step is `tdd-plan`.
3. If the skill `tdd-plan` is available: continue with it.

## Real test

```
Q<number>: Does this feature get a real test? An agent then uses the whole feature like a real user, once, when every task is done.
a) Yes (recommended)
b) No
```

In the spec, the section `## Real test` holds one word alone: `yes` or `no`.

## Spec

```
# Spec: <feature>

Status: draft

## Goal
<1 to 3 sentences: what the feature does>

## Behaviors
- B1: given <input>, the result is <result>.
- B2: given <input>, the result is <result>.

## Parts
- P1: <name>. Code: `<file>`. Behaviors: B1. Uses: None
- P2: <name>. Code: `<file>`. Behaviors: B2. Uses: P1

## Out of scope
- <what the feature does not do>, or `None`

## Test command
`<one shell command, run from the project root, that builds and runs all the tests>`

## Real test
<yes or no>
```
