# CLI

Format of the skill `prototype` for a command line.

The prototype is a Markdown file: the transcript of a terminal session. The tool is not written: no script, no source file.

- One code block per case, under a title that names the case. The first case is the help: `$ <tool> --help`.
- A command is a line that starts with `$ `. The lines under it are exactly what the final tool prints.
- After the output of a command that fails, the line `[exit code <n>]`.

````
## A backup that does not exist

```
$ backup restore monday
error: no backup named "monday"
[exit code 1]
```
````
