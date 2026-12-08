# Program editor

The program editor is a form in the [web dashboard](web-dashboard.md) for writing a phase without editing a text file. You add sections and steps, move them around, and fill in each step's fields. The [plan checker](plan-checker.md) and the time estimate update as you type. When the plan is clean, one click hands it to Loopster. You can also change a phase that waits in the queue, and add notes or steps to the phase that is running.

Before you start: the web dashboard running (`loopster web`) and unlocked with the write token or a token that allows the editor ([Tokens and permissions](tokens.md)). A phase is a list of steps; [Writing phases by hand](writing-programs.md) explains what makes a good step.

Contents: [Open the editor](#open-the-editor) · [Sections and steps](#sections-and-steps) · [Move steps and sections](#move-steps-and-sections) · [The fields of a step](#the-fields-of-a-step) · [The plan check](#the-plan-check) · [The estimate](#the-estimate) · [Start from a template or a file](#start-from-a-template-or-a-file) · [Drafts](#drafts) · [Submit](#submit) · [Change a queued phase](#change-a-queued-phase) · [Add to the running phase](#add-to-the-running-phase) · [Permissions](#permissions) · [If something goes wrong](#if-something-goes-wrong)

## Open the editor

1. Open the web dashboard and pick the project.
2. Unlock the page with the 🔒 button.
3. Open the **Controls** drawer. Under **Program editor** there are three buttons:
   - **New program…** opens an empty phase.
   - **Edit queued…** opens the first phase in the queue. Each queued phase in the queue list also has its own **Edit…** button.
   - **Running: notes and steps…** opens the running phase, mostly read only.

The editor opens over the page. **Escape** or **✕ Close** closes it. If you have changes that are not saved as a draft, it asks first.

## Sections and steps

A new phase has two sections. **Context loading** tells each worker what to read first. Keep it, since Loopster needs it. The second section, "T1 — First topic", holds the first step.

- Each section has a **Section** title and a **Context** line: the folders or files its steps work in.
- **+ Step** adds a step at the end of a section. **+ Section** adds a new section. Loopster gives it the next free number.
- **Delete** removes a step. Other steps that waited for it no longer do.
- **Delete section** removes a section and its steps, after asking.
- Give the phase a **Title** and a **Slug**: a short name of small letters, digits and dashes, such as `csv-export`.

Each field has an ⓘ button that says what it is for.

## Move steps and sections

There are three ways to change the order:

- Drag a step by its ⠿ handle and drop it where it should go.
- Click a step's **↑** or **↓** button.
- With a step selected, press **Alt+↑** or **Alt+↓**. **Alt+Shift+↑** or **Alt+Shift+↓** moves its whole section.

Moving a step does not change its number. Loopster still runs steps from top to bottom.

## The fields of a step

| Field | What to write |
|---|---|
| **Step** | What to do. Start with a short, plain title, then the details. |
| **Rung** | Which model and effort run the step, such as `sonnet-medium`. Pick the cheapest that will do it well. Empty = Loopster's default. |
| **est** | The expected time, such as `12m`. Empty = an automatic guess (see [The estimate](#the-estimate)). |
| **tok** | The expected tokens, such as `3M`. Empty = an automatic guess. |
| **tests** | How many tests the step runs: `full`, `smart`, `changed`, `fast` or `off`. Empty = the project's setting. |
| **par** | Tick it when the step may run at the same time as others ([Parallel steps](parallel.md)). |
| **after:** | The steps that must be done first. Loopster can run later steps while one is stuck, but never one that waits for it. |
| **Files** | The files the step starts from. |
| **Verify** | The commands that prove the step works, such as `make test`. |

A step that came from a file may carry a tag the form does not know. The editor shows it as "Tag kept as written" and leaves it as it is until you change a tag field.

## The plan check

While you type, the editor runs the [plan checker](plan-checker.md) on the phase. The **Plan check** box lists each error and warning with the step it is about. Errors must be fixed before you can submit: the submit button says "Fix the plan checker's errors first". Warnings are advice; you may submit with them.

![The program editor with a saved demo draft open: the steps with their fields, a warning under a step, and the plan check and estimate on the right](images/web-editor.png)

## The estimate

The **Estimate** box shows the time and tokens of each step that has not run yet, the total, and the total per rung. A step without `est` or `tok` gets a guess, marked "(auto)". The guess is the typical time and tokens of earlier steps on the same rung in this project. Type a value to replace the guess.

## Start from a template or a file

- **Template:** pick one in the **Template…** list and click **Use template**. The steps of the [template](templates.md) appear with their gaps, such as `{{GOAL}}`. Replace each gap with your value.
- **Import steps file…:** pick a steps file (`.md` or `.txt`, at most 256 KB) from your computer. Its sections and steps fill the editor.

Both replace what is in the editor, after asking.

## Drafts

**Save draft** keeps your work in the project, in `loopster/.state/drafts/`. The **Open draft** list shows the saved drafts; pick one to go on with it. **Delete draft** removes the one that is open. A draft stays only on this computer and never reaches Loopster until you submit it.

If the same draft is open in two browser tabs, the second save is refused. Reload the draft and make your change again.

## Submit

For a new phase, click **Submit to the queue**. The editor saves the draft, runs the plan check once more and hands the phase to Loopster. Loopster starts it at once when nothing is running, or puts it in the queue after the running phase. You see "✓" and the phase in the queue list of the Controls drawer.

The same can be done in the terminal with `loopster/new_program.sh` ([Writing phases by hand](writing-programs.md)) or `loopster new` ([Templates](templates.md)).

## Change a queued phase

1. In the Controls drawer, click **Edit…** next to the queued phase.
2. Change what you like, as for a new phase.
3. Click **Replace the queued phase**.

The new steps take the place of the old ones in the queue. Loopster refuses the change when the phase started in the meantime, or when its file changed after you opened it. Then open it again and redo the change.

## Add to the running phase

The phase that is running opens read only, with two buttons:

- **Add note** under a step that has not started. Loopster passes the note to the worker that runs it, and the note wins over the step's text.
- **+ Append step** adds a step at the end of the phase.

Click **Submit notes and steps**. Steps that are done or running cannot change, and earlier notes cannot be edited. If Loopster finished a step while you wrote, the submit is refused: reload and try again.

## Permissions

With the write token, everything works. A scoped token needs these [permissions](tokens.md):

| To | Permission |
|---|---|
| Save or delete a draft | `editor.drafts` |
| Submit a new phase | `queue.program` |
| Replace a queued phase | `queue.edit` |
| Add a note to the running phase | `request.note` |
| Append a step to the running phase | `request.append-step` |

The `editor` preset holds all of them.

## If something goes wrong

- **The buttons are greyed out.** The page is locked, or your token lacks the permission. Hover over the button to see why.
- **"Edit queued…" is greyed out.** Nothing waits in the queue.
- **"draft changed in another tab".** The draft was saved elsewhere. Reload it.
- **"the plan checker reports … error(s)".** Fix the errors in the **Plan check** box, then submit again.
- **"the draft needs a slug".** Fill in **Slug** with small letters, digits and dashes.
- **"the running program only takes notes and appended steps".** You changed or removed a step of the running phase. Close the editor without saving and open it again.
- **"needs kit 3.7".** The project's Loopster is too old for the editor. Update it with `loopster update` and install it again in the project ([Install](install.md)).

Next: [Templates](templates.md), or [Writing phases by hand](writing-programs.md) for what makes a good step.
