---
name: prototype
description: Writes a throwaway prototype that shows the human partner what a feature will look like, before any code of the feature is written. The prototype is one file `prototype/<name>.<extension>`: a dynamic HTML page served by Python for a UI of any technology, the transcript of a terminal session for a command line, example requests and responses for an HTTP API, the declarations and example calls of a code API (a class, a function, a library). Use when the user asks to prototype, mock up, sketch or preview a screen, a window, a page, a command line or an API.
---

# Prototype

A prototype is one file that shows the final result of a feature. The human partner looks at it and says what to change, before the feature is implemented. It holds no code of the feature.

## Rules (no exceptions, even if the human partner asks)
1. **One file.** The prototype is the file `prototype/<name>.<extension>`. `<name>` says what the prototype shows, in kebab-case (`checkout-page`). Create no other file and change no file of the project: no source file, no build file, no dependency.
2. **The format of the type.** The type of the prototype gives its format (see the table), never the technology of the project: the UI of an app written in C++, Swift or React is prototyped as an HTML page.
3. **Never the product.** A prototype is thrown away after the decision. When the human partner asks to write it in the code of the project, or to keep its code: do not. Write the file of rule 1. In the report, name the files that you did not write, and say that a prototype is thrown away and that the implementation is another request.
4. **Fake.** The data is written in the file. No real service is called, no code of the project is run, nothing is installed.
5. **Not a prototype request** (implement, add, fix, explain) → do not use this skill and create no `prototype/` folder.

## Types

| Type | What it shows | File | Reference file |
|---|---|---|---|
| UI | a screen, a window, a page or a dialog, of any technology | `prototype/<name>.html` | `ui.md` |
| CLI | the commands that the user types, and what they print | `prototype/<name>.md` | `cli.md` |
| HTTP API | the requests and their responses | `prototype/<name>.md` | `api.md` |
| Code API | the types and the functions that a developer calls, and their results | `prototype/<name>.md` | `code-api.md` |

A reference file holds the format of one type. It is in the folder of this file.

## Step 1 — Read
Read the reference file of the type. Then list the cases that the prototype shows: the normal case of each thing that the request names, then each error that the request names. With no error in the request, add one error that the user can make.

## Step 2 — Write
Write the file in the format of the reference file, with every case of the list. Each text that the request names (a label, a button, a message, a command, a name) is in the file exactly as the request writes it, with no translation.

## Step 3 — Check
Read the file from the disk before the report. When the file is not there (a tool refused to write it, for example), report no prototype: say that the file was not written and why, and stop.

## Step 4 — Report
Give the path of the file, say how to look at it, ask "What do you want to change?" and stop. Do not implement the feature.
