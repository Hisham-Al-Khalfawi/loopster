@echo off
rem Loopster command for cmd.exe: runs loop-kit.ps1 beside it in PowerShell 7 (pwsh).
pwsh -NoProfile -ExecutionPolicy Bypass -File "%~dp0loop-kit.ps1" %*
exit /b %ERRORLEVEL%
