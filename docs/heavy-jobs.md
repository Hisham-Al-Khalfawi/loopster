# Heavy jobs

A heavy job is a command that needs a lot of memory or processor time, such as a full test run, a build or a security scan. Several of them at once can fill the computer's memory, and the system then ends programs to save itself. Loopster has a small command that prevents this: it waits until the computer has room, and then starts the job.

The AI sessions that do your steps use this command by themselves. You can use it too, in the terminal or in your own scripts.

Before you start: a project with Loopster 4.13 or later ([Install](install.md)). Run the commands from the project folder.

Contents: [The two kinds](#the-two-kinds) · [Start a heavy job](#start-a-heavy-job) · [While it waits](#while-it-waits) · [How Loopster learns the size](#how-loopster-learns-the-size) · [Scripts that start several copies](#scripts-that-start-several-copies) · [If you had your own heavy.sh](#if-you-had-your-own-heavysh) · [If something goes wrong](#if-something-goes-wrong)

## The two kinds

| Kind | Use it for | How many at once |
|---|---|---|
| `shared` | Tests, type checks, documentation and security checks | As many as fit on the computer |
| `solo` | Building images, browser tests, anything that uses one shared port, database or folder | One at a time in this project, when it fits |

Choose `solo` when two copies would disturb each other. Otherwise choose `shared`. A `shared` job runs at low priority, so the computer stays quick for you.

There is no fixed number of `shared` jobs. Loopster looks at the free memory and the processors before each one. One heavy job may always run, even on a full computer, so the work never stands still.

## Start a heavy job

1. Put `loopster/heavy.sh` and the kind in front of your command.
2. Run it.

**Linux / macOS (bash)**

```bash
loopster/heavy.sh shared npm test
loopster/heavy.sh solo docker build .
```

**Windows (PowerShell 7)**

```powershell
.\loopster\heavy.ps1 shared npm test
.\loopster\heavy.ps1 solo docker build .
```

What you see: the normal output of your command. The exit code (the number that tells a script whether the command worked) is the command's own too. So you can use it in scripts without other changes.

Options go before `shared` or `solo`:

| Option | What it does |
|---|---|
| `--mem 3G` | The most memory the job needs. Write `800M` or `3G`. |
| `--name unit-tests` | The name under which Loopster remembers the job's memory. Without it, the name comes from the command. |
| `-w 300` | Give up after 300 seconds of waiting. Nothing is started then, and the exit code is 75. Without it, the job waits as long as it takes. |

```bash
loopster/heavy.sh -w 300 --mem 900M --name unit-tests shared npm test
```

```powershell
.\loopster\heavy.ps1 -w 300 --mem 900M --name unit-tests shared npm test
```

To join several commands on Linux or macOS, use `sh -c`: `loopster/heavy.sh shared sh -c 'npm run build && npm test'`.

## While it waits

When there is no room yet, the job prints one line and waits:

```text
heavy: waiting for room: memory allows no more (2 heavy jobs running)
```

A `solo` job can also wait for another one of the same project:

```text
heavy: waiting for its turn: another solo job of this project is running
```

It starts by itself as soon as it can. While a heavy job waits for room, Loopster starts no more steps side by side, so the job gets its turn. A small job may go before a big one that does not fit yet, but not once the big one has waited 5 minutes.

To see all running and waiting jobs, run `loopster capacity`. The status table and the web page show a line such as "Heavy jobs: 2 running, 1 waiting (memory allows no more)". The reasons are explained in [Parallel steps](parallel.md#see-how-many-fit-and-why-no-more).

A heavy job may start another heavy job. The inner one does not wait for the outer one, so the two never block each other.

## How Loopster learns the size

Loopster measures how much memory each job uses and remembers it under the job's name, for each project. The next time, it sets aside that much and a little more.

The first time it knows nothing, so it counts 3 GB. That is careful, and for a small job it is too much: fewer jobs then run at once. Give `--mem` to get a better answer from the first run on. For example, a job that needs 0.7 GB counts as 3 GB on its first run and as about 0.8 GB on its second.

Also give `--mem` when the job starts containers (for example with Docker). Their memory does not belong to the command that started them, so Loopster cannot measure it.

`--mem` is not a limit. A job that needs more gets more.

## Scripts that start several copies

Some scripts start several copies of a test run themselves. Such a script should not use a fixed number. Let it ask how many copies fit now:

1. Start the script itself as a heavy job: `loopster/heavy.sh solo ./run-tests.sh`.
2. Inside the script, ask for the number. Give the memory of one copy and the most copies you want:

```bash
copies=$(python3 -B loopster/engine/capacity.py fit --mem 900M --max 8)
```

```powershell
$copies = py -3 -B loopster\engine\capacity.py fit --mem 900M --max 8
```

3. Start that many copies.

What you see: the command prints one number, for example `4`. Inside a heavy job it is at least 1, and Loopster sets the memory for all copies aside. Outside a heavy job nothing is set aside, and the number can be 0.

Each copy needs its own port, its own database and its own temporary folder. Otherwise the copies disturb each other.

## If you had your own heavy.sh

Some projects already had a script with this name. The installer keeps it as `loopster/heavy.project.sh` (Windows: `heavy.project.ps1`) and tells you. Loopster's command takes its place. Copy anything special you need from the old file into your own script, outside the `loopster/` folder.

## If something goes wrong

- **The job waits for a long time.** Run `loopster capacity` to see why. Close programs you do not need, or give `--mem` when the job is smaller than 3 GB. See also [A heavy job waits](troubleshooting.md#a-heavy-job-waits).
- **"The computer ran out of memory and ended this job."** The system ended the job to save the rest. On Linux, Loopster marks heavy jobs so that they are ended first, not your runner or your terminal. Run it again: Loopster sets more memory aside for it next time.
- **"No room after 300 s … Nothing was started."** The time you gave with `-w` was over (exit code 75). Try again later or give more time.
- **"Python is missing, so heavy jobs run one at a time."** Install Python 3 ([Install](install.md)). Without it Loopster cannot look at the computer.
- **A long job ends together with the step on Windows.** Start it on its own: `.\loopster\detach.ps1 tests .\loopster\heavy.ps1 shared npm test`. Its output goes to `loopster\tests.log`.

Next: [Parallel steps](parallel.md) · [Configuration](configuration.md#room-for-steps-and-heavy-jobs) · [Documentation home](README.md)
