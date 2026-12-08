---
description: Install or update the Loopster runtime (kit, CLAUDE.md block) after installing or updating the plugin
allowed-tools: Bash
---

Install or update the Loopster runtime on this machine. The plugin provides the skills `loopster:program` and `loopster:status` (and the old names `loopster:loop-program` and `loopster:loop-status` as short redirects until Loopster 5.0); this command installs everything else: the kit in `<claude home>/loopster/` and the Loopster block in `<claude home>/CLAUDE.md` (the rest of that file is kept, a backup is written first). <!-- names: old -->

Plugin root: `${CLAUDE_PLUGIN_ROOT}`

1. Run setup from the plugin root with the Bash tool. Use the absolute path above; the variable is not set inside Bash commands.
   - Linux and macOS: `bash "${CLAUDE_PLUGIN_ROOT}/setup.sh" --from-plugin`
   - Windows: `pwsh -NoProfile -File "${CLAUDE_PLUGIN_ROOT}/setup.ps1" -FromPlugin`
   Setup runs the kit self-test at the end (a few minutes). Add `--no-test` (Windows: `-NoTest`) only if the user asked to skip it.
2. Show the user the output's last lines: the installed version, the self-test result, and any warning (for example a missing `claude`, `python3` or `tmux`).
3. Tell the user:
   - After `/plugin update loopster@loopster`, run `/loopster:setup` again: the plugin update brings new skills, this command updates the kit.
   - To put Loopster into a project: `<claude home>/loopster/install.sh <repo>` (Windows: `pwsh -NoProfile -File <claude home>\loopster\install.ps1 <repo>`), or just ask for a multi-step task in that project.
   - To remove everything: `<claude home>/loopster/uninstall.sh` (Windows: `uninstall.ps1`), then `/plugin uninstall loopster@loopster`.

$ARGUMENTS
