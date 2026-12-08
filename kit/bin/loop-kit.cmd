@echo off
rem names: old-file - the old command name, an alias of loopster until Loopster 5.0: runs loopster.ps1 beside it.
pwsh -NoProfile -ExecutionPolicy Bypass -File "%~dp0loopster.ps1" --alias loop-kit.cmd %*
exit /b %ERRORLEVEL%
