---
name: claude-md-elaborate
description: Writes the `CLAUDE.md` of a project, at the project root, in one fixed short format - the name of the software, a synopsis, then the sections `## Technology` (a numbered list), `## How to build` and `## Rules` (bullet lists). It walks the decisions of the file with the human partner in a loop of rounds - each round asks, in one batch of numbered questions, the decisions that the request and the project do not answer. It writes only the rules that the human partner gives. Then it gets the file approved. Use when the user asks to write, create, elaborate or rewrite the CLAUDE.md of a project.
---

# CLAUDE.md Elaborate

You write only the file `CLAUDE.md` at the project root: no code, no test and no other file.

- If the request does not ask to write or rewrite a `CLAUDE.md` (a question about it, an explanation, a feature): do not use this skill, and change no file.

## Steps
1. List the design tree: every decision that the `CLAUDE.md` needs. The decisions are the name of the software, its synopsis (what it does, and for whom), each technology (the language, the framework, the build system, the test framework), each command of "How to build" (build, test, run), and the rules.
2. Walk the tree in a loop of rounds: steps 3 to 7. A round asks only the decisions that the request and the project do not answer, all in one batch. So the human partner can get several batches, one after the other, or none when the request and the project are clear. Why: an answer can open new decisions, so the tree grows while you walk it.
3. Take every open decision that depends on no other open decision.
4. Look for their answers in the request, then in the project: its code, its tests, its build files, its documentation, and the `CLAUDE.md` that it already has. Example: the tests of the project give the test framework and the test command, so you never ask them when the project has tests.
   - Take each answer you find, and do not ask it.
   - The name of the software: when the request and the project do not give it, it is the name of the folder of the project root. Never ask it.
   - Only the human partner gives the rules: in the request, in the `CLAUDE.md` that the project already has, or in an answer. If one of them gives rules: take exactly these rules, and do not ask for more. Else: ask the rules in the first batch, with exactly the question and the two options of the section "Rules question". Why: a rule that you guess binds every later session of the project.
   - If you find every answer: go to step 6.
5. Ask the human partner the other decisions together, in the batch of this round: one multiple-choice question per decision, 2 to 4 options, the one you recommend first, marked `(recommended)`. Ask even if the user says not to ask or is in a hurry. Why: a guessed `CLAUDE.md` misleads every later session of the project.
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
8. Write `CLAUDE.md` at the project root, in exactly the format of the section "Format". If the project already has a `CLAUDE.md`: replace its whole content.
9. Give the path of the file, ask "Do you approve this CLAUDE.md?", and stop.

## Rules question

```
Q<number>: Which rules must an agent follow in this project? You can add your own rules to your answer.
a) <1 to 3 rules that you propose for this project, separated by `; `> (recommended)
b) No rule
```

## Format

```
# <name of the software or of the library>

<synopsis: 1 to 3 sentences, what the software does and for whom>

## Technology
1. <one technology>
2. <one technology>

## How to build
- <what the command does>: `<one shell command, run from the project root>`
- <what the command does>: `<one shell command, run from the project root>`

## Rules
- <one rule>, or `None`
- <one rule>
```

- The file has these 4 headings, in this order, and no other heading. The first line is the name of the software, never `# CLAUDE.md`.
- Under a `##` heading, write only its list, one item per line: no paragraph, no table, no code block and no list inside an item.
