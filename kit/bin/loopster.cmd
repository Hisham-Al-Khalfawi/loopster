@echo off
rem Loopster command for cmd.exe: runs loopster.ps1 beside it in PowerShell 7 (pwsh).
pwsh -NoProfile -ExecutionPolicy Bypass -File "%~dp0loopster.ps1" %*
exit /b %ERRORLEVEL%
