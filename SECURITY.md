# Security policy

## Reporting a vulnerability

Please report security problems **privately**. Do not open a public issue.

1. Open the repository's **Security** tab.
2. Choose **Report a vulnerability** (GitHub private security advisories).
3. Describe what you found, the Loopster version (`<kit home>/VERSION`), your operating system, and the steps to reproduce it. Remove tokens, paths and other personal data from logs first.

Only the maintainers can read the report. Answers are best effort. We will agree on a fix and a disclosure date with you. We credit reporters who want credit.

## Supported versions

Only the newest release receives security fixes.

## What counts

Loopster runs Claude Code workers unattended on your machine, so the interesting problems are the ones that cross a boundary the documentation promises:

- the web dashboard accepting a change without the write token, or listening on an address other than `127.0.0.1`;
- a sandboxed worker (`LOOPSTER_SANDBOX`) writing outside what [Sandbox](docs/sandbox.md) says it may write;
- the runner or an installer overwriting files it says it keeps, or pushing a repository it says it never pushes;
- secrets (tokens, `config.env`, credentials) printed to a log, a dashboard or a commit.

[Security](docs/security.md) states what Loopster does and does not protect against. A worker with `LOOPSTER_SANDBOX=off` can do whatever your user account can do: that is documented behaviour, not a vulnerability.
