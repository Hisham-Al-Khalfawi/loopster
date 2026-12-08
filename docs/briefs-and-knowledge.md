# Briefs, knowledge files and learned pitfalls

Every step runs in a fresh Claude session that remembers nothing. Before it can work, it has to find out how your project is built and what the rules are. Loopster keeps three kinds of notes so that this takes less time and fewer tokens.

A **brief** sums up one phase's rules and files. The **knowledge files** describe your project's code. **Learned pitfalls** are mistakes earlier attempts made more than once, with what worked instead. This page explains each one, how to look at it and how to turn it off.

Before you start: a project with Loopster installed ([Install](install.md)). Words in bold are defined in the [Glossary](glossary.md). Commands are given for **Linux / macOS (bash)** first and **Windows (PowerShell 7)** second; run them from the project's root folder.

Contents: [How they fit together](#how-they-fit-together) · [Briefs](#briefs) · [Look at a brief](#look-at-a-brief) · [Knowledge files](#knowledge-files) · [Look at the knowledge files](#look-at-the-knowledge-files) · [Learned pitfalls](#learned-pitfalls) · [Look at and remove pitfalls](#look-at-and-remove-pitfalls) · [What never goes into these files](#what-never-goes-into-these-files) · [Settings](#settings) · [If something goes wrong](#if-something-goes-wrong)

## How they fit together

- The **knowledge files** belong to the project. They last from phase to phase and describe the code as it is now.
- A **brief** belongs to one phase. It copies the rules that phase needs and points to the parts of the knowledge files its steps use.
- **Learned pitfalls** live inside the knowledge files. Every brief shows them to every worker.

Your own rule files stay the source of truth. A brief or a knowledge file is a shorter view of them, and Loopster notices when they drift apart.

You do not have to write any of these yourself. When you plan a phase with Claude Code, the planning session writes the brief. Older projects and phases get their knowledge files and briefs when a phase starts: see [Older projects are adopted automatically](concepts.md#older-projects-are-adopted-automatically).

## Briefs

A brief is one file per phase: `loopster/briefs/<phase name>.md`. A queued phase keeps its brief in `loopster/queue/briefs/` until it starts. A brief has these parts:

- **The shared part.** What every step of the phase needs: the owner's decisions, the project rules copied word for word, the commands, the safety rules and the pitfalls.
- **One part per topic.** A topic is one `## ` section of the steps file. Its part holds the decisions and rules of that topic only, and an exact list of the files its steps change.
- **The sources.** Every file the brief was made from, each with a fingerprint. A fingerprint is a short code computed from the file's text, so any change to the file shows.
- **Not applicable.** Each rule the brief leaves out, with the reason why.

What a worker reads: the shared part and its own topic's part, instead of all the rules and context files. That saves the search turns at the start of every step.

**When a source changes.** A changed rule file never stops Loopster. The brief is then **stale**: before each step, Loopster compares the fingerprints. It shows the worker the lines that changed, and those lines win over the brief. The next review step brings the brief up to date and records the new fingerprints.

## Look at a brief

1. In the terminal, the status view prints `brief: on`, `brief: off` or `brief: stale` with the stale sources, right under its title. A phase without a brief prints no such line.
2. To read what the worker of one step reads, run `loopster brief topic` with the step's id.
3. To see which sources changed since the brief was written, run `loopster brief stale`.
4. To see whether briefs pay off, run `loopster brief gain`. It compares turns, tokens and time per model for first attempts with and without a brief. It needs at least 5 attempts on each side.

**Linux / macOS (bash)**

```bash
loopster brief topic S014 --repo ~/projects/demo-shop
loopster brief stale --repo ~/projects/demo-shop
loopster brief gain --repo ~/projects/demo-shop
```

**Windows (PowerShell 7)**

```powershell
loopster brief topic S014 --repo "$HOME\projects\demo-shop"
loopster brief stale --repo "$HOME\projects\demo-shop"
loopster brief gain --repo "$HOME\projects\demo-shop"
```

On the web page, a phase that has a brief shows a **Brief** button on its row in the phases table. It opens a read-only window with the sources and their state (fresh, stale or missing), the shared part, each topic and the not-applicable list. The current step's topic is open.

The other actions of `loopster brief` are for people who write briefs by hand. The `skeleton` action writes an empty brief from a steps file. The `check` action finds missing rules and other mistakes. The `stamp` action records the new fingerprints after an update. See [the brief command](loopster-cli.md#brief).

![loopster brief gain in a terminal: for each model and effort, the finished first attempts without a brief and with one, and the change, which says not enough data while there are few runs.](images/cli-brief-gain.png)

## Knowledge files

The knowledge files are three files in `loopster/knowledge/`:

| File | What it holds |
|---|---|
| `map.md` | The project's parts (modules) and where the code starts (entry points). |
| `facts.md` | The stack, the build and test commands, the names of the environment variables, the database schemas, and the learned pitfalls. |
| `contracts.md` | The web routes, data models, file formats, command-line commands and settings other code relies on. |

Each file is split into short entries. Every entry has a label (an **anchor**, such as `k-commands-tests`) and a `Sources:` line with the files it describes and their fingerprints. A brief can point to an entry by its anchor, and the worker gets just that entry.

**Keeping them current.** A worker that adds, moves or removes a module, route, setting or command updates the matching entry in the same commit. When a described file changes and nobody updated its entry, that entry is **stale**. The worker that reads it is told so, and the next review step checks and fixes it. Upgrading Loopster or starting a new phase never touches these files.

## Look at the knowledge files

1. Run `loopster knowledge stale` to list the entries whose files changed since they were checked.
2. Run `loopster knowledge section` with an anchor to print one entry.
3. Run `loopster knowledge check` after you edit the files by hand. It ends with exit code 0 when there is no mistake.

**Linux / macOS (bash)**

```bash
loopster knowledge stale --repo ~/projects/demo-shop
loopster knowledge section k-commands-tests --repo ~/projects/demo-shop
loopster knowledge check --repo ~/projects/demo-shop
```

**Windows (PowerShell 7)**

```powershell
loopster knowledge stale --repo "$HOME\projects\demo-shop"
loopster knowledge section k-commands-tests --repo "$HOME\projects\demo-shop"
loopster knowledge check --repo "$HOME\projects\demo-shop"
```

You may edit the files yourself. After an edit, run `loopster knowledge stamp` with the anchors you checked, so they count as current again. The `skeleton` action writes the three files with placeholders for a project that has none. See [the knowledge command](loopster-cli.md#knowledge).

![loopster knowledge stale in a terminal: 1 of 6 entries is stale because the file it describes, services/cart/cart.py, changed.](images/cli-knowledge-stale.png)

## Learned pitfalls

Sometimes workers make the same mistake again and again: a test command with a wrong option, a file that sits somewhere else. Loopster watches for this after every attempt. When a command fails the same way in 3 attempts, and a later attempt shows what worked instead, Loopster writes the pair down. It goes into the "Learned pitfalls" part of `loopster/knowledge/facts.md`. From then on, every worker reads it before it starts.

- **No AI involved.** Loopster finds pitfalls by fixed rules: no extra Claude session, no network.
- **Removed on its own.** When the failing command later works after all, the pitfall is wrong and Loopster removes it.
- **Checked by reviews.** A review step checks the pitfalls of its topic and drops one that no longer fits the project.
- **Optional proposals.** With `LOOPSTER_PITFALLS_PROPOSE` set to `1`, review steps may also suggest up to 3 pitfalls the rules did not catch. This costs tokens, so it is off by default.

A learned or dropped pitfall writes a line to `loopster/loopster.log`. You can get a notification for it too: see [Notifications](notifications.md). The step window on the web page lists the pitfalls a step's topic carries.

## Look at and remove pitfalls

1. Run `loopster pitfalls list` to see each pitfall with the attempts that showed it. Nothing is printed when there are none.
2. Run `loopster pitfalls candidates` to see mistakes seen fewer than 3 times.
3. To remove a pitfall that is wrong, run `loopster pitfalls drop` with its anchor and a reason.

**Linux / macOS (bash)**

```bash
loopster pitfalls list --repo ~/projects/demo-shop
loopster pitfalls drop k-pitfall-3 --reason "the build command changed" --repo ~/projects/demo-shop
```

**Windows (PowerShell 7)**

```powershell
loopster pitfalls list --repo "$HOME\projects\demo-shop"
loopster pitfalls drop k-pitfall-3 --reason "the build command changed" --repo "$HOME\projects\demo-shop"
```

Do not edit the learned pitfalls by hand: Loopster writes and removes them itself. See [the pitfalls command](loopster-cli.md#pitfalls).

## What never goes into these files

Briefs and knowledge files are your project's own text. Their checks keep three things out:

- **Secrets.** Keys, tokens, passwords and private keys are refused. The check names the file and line, never the value. Environment variables appear by name and purpose only.
- **Personal data.** E-mail addresses and paths to your home folder are refused. Write a path inside the project instead.
- **Copied rules.** The knowledge files link to your rule files instead of copying them.

These files never leave your machine through Loopster. They are not part of a Loopster download or bundle. Of your personal `~/.claude/CLAUDE.md`, a brief reads only the Loopster block. Learned pitfalls store short patterns and counts only, never the text of a session.

## Settings

All of them are in the Worker group and apply from the next attempt on.

| Setting | Default | What it does |
|---|---|---|
| `LOOPSTER_BRIEF` | `1` | `1`: workers read the phase's brief when it has one. `0`: they read the full rules and context files, which costs more tokens. |
| `LOOPSTER_KNOWLEDGE` | `1` | `1`: the knowledge files are used and kept current. `0`: they are left alone. |
| `LOOPSTER_PITFALLS` | `on` | `off`: Loopster stops learning pitfalls. The pitfalls already written stay. |
| `LOOPSTER_PITFALLS_PROPOSE` | `0` | `1`: review steps may suggest pitfalls too. |

**Linux / macOS (bash)**

```bash
python3 loopster/controls.py set LOOPSTER_BRIEF 0
python3 loopster/controls.py set LOOPSTER_PITFALLS off
```

**Windows (PowerShell 7)**

```powershell
py -3 loopster\controls.py set LOOPSTER_BRIEF 0
py -3 loopster\controls.py set LOOPSTER_PITFALLS off
```

You can also change them on the web page, under Settings › This project › Worker. The full list is in [Controls](controls.md).

## If something goes wrong

- **The status view says `brief: stale` for a long time.** Workers still read the changed lines, so nothing breaks. The next review step updates the brief. To do it yourself, update the brief's text, then run `loopster brief check` and `loopster brief stamp`.
- **`loopster knowledge check` reports a secret or a home path.** Remove the value from the line it names, and write the variable's name or a path inside the project instead.
- **A pitfall tells workers something wrong.** Remove it with `loopster pitfalls drop`, as shown above.
- **A step keeps repeating the same mistake inside one attempt.** That is the repeat guard's job, not the pitfalls': see [The repeat guard](concepts.md#the-repeat-guard).

Next: [Concepts](concepts.md) · [Writing phases by hand](writing-programs.md)
