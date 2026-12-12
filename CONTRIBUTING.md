# Contributing to Loopster

Thank you for helping. This page tells you how to set up, test and submit a change. By taking part you agree to the [Code of Conduct](CODE_OF_CONDUCT.md). Report security problems privately, as [SECURITY.md](SECURITY.md) says, not in an issue.

Questions and ideas: use Discussions. Bugs and feature requests: use the issue forms. Look for an existing issue first.

## What the project is made of

- `kit/`: the runtime. Bash scripts (Linux, macOS), PowerShell 7 scripts in `kit/win/` (Windows), Python 3 standard-library tools, and the web dashboard in `kit/web/` (plain HTML, CSS and JavaScript).
- `skills/`, `claude-md/`: the two Claude Code skills and the block that setup writes into `CLAUDE.md`.
- `docs/`: the user documentation. `tools/`: the demo, the screenshot tools and the documentation generators and checker.
- `setup.sh`, `setup.ps1`, `uninstall.*`, `make_bundle.sh`: install and release.

There is no package to install: no pip, no npm, no build step, no CDN. Please keep it so.

## Set up

You need `git`, `python3` 3.9 or later and Node.js 22 (only for the web tests). On Linux and macOS you also need `bash` 4 or later, `tmux`, `flock`, `setsid` and GNU `timeout`; on Windows you need PowerShell 7. [Install](docs/install.md) lists the packages for each system, including the Homebrew packages for macOS.

**Linux / macOS (bash)**

```bash
git clone https://github.com/halkhalfawi-cpu/loopster.git
cd loopster
```

**Windows (PowerShell 7)**

```powershell
git clone https://github.com/halkhalfawi-cpu/loopster.git
cd loopster
```

Work from the clone. Do not run `kit/start.sh` or `kit/win/start.ps1` from the source tree: they start a runner for the directory they sit in. Use `loopster demo` (after `./setup.sh`) to try your change on fictional projects; it never calls the real `claude`.

## Run the tests

CI runs every suite on Linux, macOS and Windows. The tests use a stand-in for `claude` and never call the real one. Run the ones your change touches, and say in the pull request which you ran.

**Linux / macOS (bash)**

```bash
bash kit/selftest.sh                                    # the runner and installer, about 5 minutes; prints "selftest: ALL PASS"
bash kit/selftest.sh --changed --jobs auto              # only the sections your change touches
python3 -B -m unittest discover -s kit/web/tests        # web server and engine
node --test kit/web/tests/*.test.mjs                    # web page logic
python3 -B tools/check_docs.py                          # documentation: links, anchors, images, both OS forms, generated pages
```

**Windows (PowerShell 7)**

```powershell
pwsh -NoProfile -File kit/win/selftest.ps1 -Jobs auto
pwsh -NoProfile -File kit/win/tests/run.ps1 -Jobs auto
python -B -m unittest discover -s kit/web/tests
node --test (Get-ChildItem kit/web/tests/*.test.mjs).FullName
python -B tools/check_docs.py
```

Syntax checks (there is no linter): `bash -n <script>`, `python3 -m py_compile <file>`, `node --check <file.js>`, and the PowerShell parser for `.ps1` files.

Write the test first when you fix a bug: see it fail for the right reason, then fix it.

## Style

- **Match the code around you.** Do not reformat files you did not change and do not run a repository-wide formatter.
- **Bash:** start scripts with strict mode as their neighbours do (`set -u`, usually `set -euo pipefail`), quote variables, no feature newer than bash 4, no GNU-only flag without a macOS fallback.
- **PowerShell:** PowerShell 7, strict mode as the neighbouring scripts use it, no aliases in scripts, paths built with `Join-Path`.
- **Python:** standard library only, Python 3.9 compatible, UTF-8 for every file read and write, no machine-specific path.
- **Web:** plain JavaScript, no framework, no network request to another host. Everything works offline.
- **Windows and Linux together:** a feature that exists on one must exist on the other, or the page that documents it must say "only on Linux" (or "only on Windows").
- **Defaults:** a new setting defaults to the earlier behaviour. Add it to the controls catalogue so the generated reference lists it (`python3 -B tools/gen_controls_ref.py`).
- **No personal data.** No real names, e-mail addresses, host names, home paths, tokens or screenshots of your own projects in code, docs, tests, commit messages or images. Use the fictional `acme-shop` and `acme-api` demo projects.

## Documentation

Every change that a user can see needs a documentation change in the same pull request. Give each command for Linux / macOS (bash) and for Windows (PowerShell). Regenerate the generated references with `python3 -B tools/gen_cli_ref.py` and `python3 -B tools/gen_controls_ref.py`, then run `python3 -B tools/check_docs.py`: it must report 0 problems.

## Commits and pull requests

- Use [Conventional Commits](https://www.conventionalcommits.org/): `fix(runner): …`, `feat(web): …`, `docs: …`. Keep one idea per commit.
- Open a pull request against `main` and fill in its template: what and why, the linked issue, the tests you ran and on which system, the documentation you changed, and a `CHANGELOG.md` line under the next version.
- Keep a pull request small enough to read in one sitting. Large changes: open an issue or a discussion first.
- Be patient and kind with reviewers, and expect questions: the maintainers read every change with the unattended case in mind.

By contributing you agree that the copyright holder may use, change and publish your contribution as part of Loopster under its [licence](LICENSE).
