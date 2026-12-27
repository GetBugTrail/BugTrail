# Security

BugTrail runs locally on your machine. It reads your git history and the error
text you give it, and it writes investigation sessions to `.bugtrail/` inside
the project you run it in. With the AI step disabled (`--no-ai`, or
`privacy.scope = "local"`) it makes no network calls at all.

## Reporting a vulnerability

Please do not open a public issue for a security problem. Use GitHub's private
vulnerability reporting on this repository (Security tab -> "Report a
vulnerability"), which opens a private advisory visible only to the maintainer.

Useful in a report: what you ran, the BugTrail version (`bugtrail --version`),
the Python version and OS, and what an attacker could do with it.

## What counts

- Code execution or path traversal caused by a crafted stack trace or repository
  layout.
- Reading or transmitting files outside the repository the user pointed BugTrail at.
- Sending repository content to an AI provider when the privacy scope forbids it.
- Leaking `BUGTRAIL_API_KEY` (it is read from the environment and must never be
  written to `bugtrail.toml`, a session file or a report).

## Supported versions

The latest release on PyPI. This is a small project: fixes go into the newest
version rather than into backports.
