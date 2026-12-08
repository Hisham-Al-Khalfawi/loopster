# Templates

A template is a ready-made phase for a common kind of work, such as a new feature or a bug-fix sweep. You fill in a few values, such as the goal and the test command, and Loopster writes the steps file for you. This page lists every template, its values, and the two ways to use one: the `loopster new` command and the [program editor](program-editor.md).

Before you start: Loopster installed ([Install](install.md)). To hand the phase to Loopster, the project needs its own `loopster/` folder (`loopster init`, see [The loopster command](loopster-cli.md#init)).

Contents: [What a template gives you](#what-a-template-gives-you) · [The templates](#the-templates) · [The values you fill in](#the-values-you-fill-in) · [Use a template in the terminal](#use-a-template-in-the-terminal) · [Use a template in the browser](#use-a-template-in-the-browser) · [If something goes wrong](#if-something-goes-wrong)

## What a template gives you

A template is a steps file with gaps. Each gap is a **placeholder**: a name in double braces, such as `{{GOAL}}`. When you use the template, Loopster puts your value in every gap.

Every template starts with a planning step and ends with a review step. The planning step writes a plan and splits it into small steps of about 15 minutes. So a template with five steps usually grows into a longer phase once it runs.

Each step begins with a short, plain title, such as "Plan the feature." or "Review the finished feature." The rest of the step says what to do, which files to start from and how to check the result. These titles are what you see in the dashboards and the status table.

## The templates

| Name | What it is for | Steps at the start |
|---|---|---|
| `feature` | Plan, build, test and review one new feature. | 5 |
| `bugfix-sweep` | Sort a list of bugs, then fix each one with a failing test first. | 5 |
| `refactor` | Change the structure of code without changing what it does. | 6 |
| `migration` | Move from one system, format or API to another in steps you can undo. | 8 |
| `docs` | Outline, write and check user documentation. | 5 |
| `test-coverage` | Measure which code the tests reach and add tests, riskiest code first. | 5 |
| `dependency-upgrade` | Upgrade one library or tool, one breaking change at a time. | 5 |
| `research` | Answer a question with sources, measurements and a recommendation. | 5 |

`loopster templates` prints this list on your computer.

## The values you fill in

Each template asks for its own values. A value with a default can be left out. A value without one is needed.

| Value | Used by | What to give | Default |
|---|---|---|---|
| `TITLE` | all except `dependency-upgrade` | A short title for the phase. | the goal |
| `GOAL` | all | What the phase must achieve, in one or two sentences. | needed |
| `TEST_CMD` | all except `docs` and `research` | The command that runs your tests, such as `make test`. | needed |
| `AREA` | all except `refactor` | The folder or files the work is in. | `.` (the whole repository) |
| `PLAN_FILE` | `feature`, `refactor`, `migration`, `test-coverage`, `dependency-upgrade` | Where the plan is written. | `docs/plan.md` |
| `BUG_SOURCE` | `bugfix-sweep` | Where the bugs are listed: an issue label, a file or a log. | needed |
| `TRIAGE_FILE` | `bugfix-sweep` | Where the sorted bug list is written. | `docs/bug-triage.md` |
| `TARGET` | `refactor` | The code to restructure. | needed |
| `FROM`, `TO` | `migration` | What you move away from, and what you move to. | needed |
| `DOCS_DIR` | `docs` | The folder of the documentation. | `docs` |
| `AUDIENCE` | `docs` | Who reads it. | new users who are not programmers |
| `OUTLINE_FILE` | `docs` | Where the outline is written. | `outline.md` |
| `CHECK_CMD` | `docs` | A command that checks the pages, such as a link checker. | needed |
| `TARGET_PERCENT` | `test-coverage` | The share of code the tests should reach. | `80` |
| `COVERAGE_CMD` | `test-coverage` | The command that measures it. | needed |
| `DEPENDENCY`, `VERSION` | `dependency-upgrade` | The library or tool, and the version to reach. | needed |
| `QUESTION` | `research` | The question to answer. | needed |
| `REPORT_FILE` | `research` | Where the answer is written. | `docs/research.md` |
| `SCRATCH_DIR` | `research` | A folder for trial code and measurements. | `scratch` |

`loopster templates show <name>` prints one template with its values and what each one means.

## Use a template in the terminal

1. See the list:

   ```bash
   loopster templates
   ```

   ```powershell
   loopster templates
   ```

2. Look at one template and its values:

   ```bash
   loopster templates show feature
   ```

   ```powershell
   loopster templates show feature
   ```

3. Write the steps file. Give each needed value with `--set NAME=value`:

   ```bash
   loopster new --template feature --set GOAL="Customers can export their orders as CSV." --set TEST_CMD="make test" --out export-steps.md
   ```

   ```powershell
   loopster new --template feature --set GOAL="Customers can export their orders as CSV." --set TEST_CMD="make test" --out export-steps.md
   ```

   You see the path of the file it wrote. Read it and change anything you like; it is a normal steps file ([Writing phases by hand](writing-programs.md)).

4. Or hand it straight to Loopster. Add `--queue` and the project:

   ```bash
   loopster new --template bugfix-sweep --set GOAL="Fix the open checkout bugs." --set BUG_SOURCE="the open issues labelled bug" --set TEST_CMD="make test" --queue --repo ~/projects/demo-shop
   ```

   ```powershell
   loopster new --template bugfix-sweep --set GOAL="Fix the open checkout bugs." --set BUG_SOURCE="the open issues labelled bug" --set TEST_CMD="make test" --queue --repo "$HOME\projects\demo-shop"
   ```

   You see the [plan checker](plan-checker.md)'s result and whether the phase was started or queued after the current one. `--no-start` queues it without starting Loopster. `--slug <name>` sets the phase's short name.

`loopster templates check` fills every template with sample values and runs the plan checker on each. Use it after you change a template.

## Use a template in the browser

1. Open the [web dashboard](web-dashboard.md), unlock it with the write token and open the **Controls** drawer.
2. Under **Program editor**, click **New program…**.
3. In the editor's top bar, pick a template in the **Template…** list and click **Use template**.
4. The editor shows the template's steps with the gaps still in them. Replace each `{{…}}` with your value.
5. Give the phase a slug and click **Submit to the queue**. The [program editor](program-editor.md) page explains each part.

## If something goes wrong

- **"no template '…'".** The name is misspelled. The message lists the right names, and so does `loopster templates`.
- **"unfilled placeholder(s)".** A needed value has no `--set`. The message names each one with what it means. Add the `--set` options and run it again.
- **"unknown placeholder(s)".** A `--set` name is not used by this template. The message lists the names it uses.
- **"--set wants KEY=VALUE with an UPPER_CASE key".** Write the name in capitals, with `=` and no spaces around it: `--set GOAL="…"`.
- **"exists (pass --force to overwrite)".** The `--out` file is already there. Pick another name, or add `--force` to replace it.
- **"not inside a git repository".** Run the command inside the project, or add `--repo <path>`.
- **"has no Loopster".** Install it in the project first: `loopster init <path>`.
- **"the plan checker found … error(s); nothing written".** A value broke a step, for example a test command with a line break. The lines above the message name each problem. Change the value and run it again.

Next: [Program editor](program-editor.md) to write or change a phase in the browser.
