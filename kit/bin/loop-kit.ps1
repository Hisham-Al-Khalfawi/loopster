# names: old-file — the old command name, an alias of `loopster.ps1` until Loopster 5.0 (RENAME.md § 5): runs
# loopster.ps1 beside it, which prints the rename notice once per day. 5.0 deletes this file.
& (Join-Path $PSScriptRoot 'loopster.ps1') --alias loop-kit.ps1 @args
exit $LASTEXITCODE
