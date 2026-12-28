# BugTrail

**Paste a stack trace, get the commits that probably caused it, with the evidence.**

Git blame tells you who last touched the line. BugTrail tells you which change broke it:
it builds an evidence graph from the trace and your git history, ranks the suspects by
rules, and shows the reason behind every score.

Free, local, no account. The AI step is optional and never decides the ranking.

[![CI](https://github.com/GetBugTrail/BugTrail/actions/workflows/ci.yml/badge.svg)](https://github.com/GetBugTrail/BugTrail/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/getbugtrail.svg)](https://pypi.org/project/getbugtrail/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**How well it works, measured.** When your traceback contains a frame from your own code,
BugTrail names the file to look at in the top three about eight times out of ten, and the exact
commit in the top three about four times out of ten. When your traceback contains no frame from
your project, it says so instead of guessing. Twenty-two real bug reports, two repositories,
misses included: [docs/accuracy.md](docs/accuracy.md).

## Try it in ten seconds

```bash
pip install "getbugtrail @ git+https://github.com/GetBugTrail/BugTrail.git"
bugtrail demo
```

`bugtrail demo` builds a four-commit repository, plants a real bug, and runs the real
investigation on it. The newest commit only edits the README; the culprit is older.

## Optional AI, your own key

The ranking never uses a model. If you want a plain-English summary on top, bring a key for Groq,
Gemini or OpenRouter and it stays on your machine: environment variable or a `600` file outside the
repository, never in the config, a session or a report. With no key, every command still works and
the report says the summary was skipped: [docs/byok.md](docs/byok.md).

## Risk signals on a pull request

```bash
bugtrail review --base origin/main    # add --coverage coverage.xml for changed-line coverage
```

One comment per pull request: which changed files are hotspots in your history, which tests to run
first, which symbols the diff removes while other code still uses them, where error handling
changed, and what the tests do not cover. It says what it did not check, and it does not grade the
pull request: [docs/pr-risk.md](docs/pr-risk.md).

## Which tests does this change touch?

```bash
bugtrail impacted --since origin/main   # or: --file src/app/cart.py
```

It lists the test files your change reaches, through the repository's own imports. Measured on
53 real commits that touched both source and tests in scikit-learn: it selected the test the
commit had to update 98% of the time, and it selected about 60% of the suite to do it. So treat
it as the order to run tests in, not as permission to skip the rest:
[docs/test-impact.md](docs/test-impact.md).

## Use it on your project

```bash
cd your-project
bugtrail init
bugtrail investigate --error trace.txt      # or:  pbpaste | bugtrail investigate
```

PyPI still carries 0.1.2; the install line above pulls the current version from git. It
becomes `pip install getbugtrail` the moment 0.2.0 is on PyPI.

The report shows the ranked root causes, every piece of evidence behind each one, and
saves the full session to `.bugtrail/sessions/` for later (`bugtrail report`).

## Requirements

- Python 3.11+
- A Git repository with commit history (BugTrail ranks root causes by blaming real commits)
- A stack trace in a supported format: **Python**, **JavaScript (V8/Node)**, or **PHP/Laravel**

## How it works

1. **Parse** the stack trace into an evidence graph (exception, frames, files, logs, database queries, dependencies).
2. **Connect** it to your repo: blame the lines that appear in the trace, scan recent commits, detect whitespace-only cosmetic commits, extract timestamped log lines, and resolve missing-module errors against your manifests (`package.json`, `composer.json`, `requirements.txt`, `pyproject.toml`).
3. **Rank deterministically** — every hypothesis gets an evidence strength with human-readable reasons (e.g. *"commit message mentions 'failed'"*). No AI required.
4. **Reason over it (optional)** — an LLM reads the ranked evidence and adds a plain-English note. The ranking is decided by evidence, never delegated to the model.

## What it does not do

- It ranks suspects from git history; it does not prove a cause. "Evidence strength"
  says how strong the evidence behind the top suspect is, not the chance it is right.
- A blame hit names the commit that last touched the failing line. That is often,
  not always, the change that caused the bug.
- Frames that point into installed packages or another machine's paths resolve only
  when the repo holds the same file; when nothing resolves, the report says so.
- Bug reports often carry no trace at all: if the issue only contains an exception
  message, there is nothing to connect to your code. This is especially common in PHP
  projects, where the useful trace is usually the one on your error page, not the one in
  the ticket.
- No runtime data: no Sentry, no tracing, no server logs unless you paste them.
- No autofix.

## AI setup

The AI step is optional and always last: it reads the ranked evidence and writes a
plain-English note. It never decides the ranking, and BugTrail is fully functional
without it.

**Free and local with Ollama (recommended, $0, nothing leaves the machine):**

```bash
ollama pull qwen2.5-coder:1.5b
bugtrail init --base-url http://localhost:11434/v1 --model qwen2.5-coder:1.5b
```

**Bring your own key** — any OpenAI-compatible provider (OpenAI, Groq's free tier):

```bash
bugtrail init --base-url https://api.groq.com/openai/v1 --model llama-3.1-8b-instant
export BUGTRAIL_API_KEY=...    # read from env; never stored in config
```

**No AI at all:** `--no-ai` forces deterministic-only mode, or set
`privacy.scope = "local"` in `bugtrail.toml`.

Local endpoints (`localhost`, `127.0.0.1`, etc.) are auto-detected and billed **$0**.
Every investigation prints an itemized AI cost ledger.

The bundled microservice in `services/bugtrail-ai/` is the same idea with a model
baked into a container. It is not published as an image yet, so building it
yourself is the only way to use it; Ollama is the shorter path.

## Privacy

| scope  | behavior                                                        |
| ------ | --------------------------------------------------------------- |
| `local`   | no AI calls at all (deterministic only)                         |
| `scoped`  | only stack frames + small snippets leave your machine (default) |
| `full`    | full files may be sent to the provider (opt-in)                 |

The API key is read from `BUGTRAIL_API_KEY` (configurable via `api_key_env`); it is
never written to `bugtrail.toml`.

## Automate it: GitHub Action for bug reports

BugTrail ships a reusable GitHub Action that investigates new bug reports and posts the
ranked root cause as a comment on the issue:

```yaml
# .github/workflows/bug-investigation.yml
on:
  issues:
    types: [opened]

permissions:
  contents: read
  issues: write

jobs:
  investigate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0        # full history for blame
      - uses: actions/github-script@v7
        id: body
        with:
          script: |
            const fs = require('fs');
            fs.writeFileSync('bugtrail-body.txt', context.payload.issue.body || '');
      - uses: GetBugTrail/BugTrail@main
        id: investigate
        with:
          error-file: bugtrail-body.txt
        env:
          BUGTRAIL_API_KEY: ${{ secrets.BUGTRAIL_API_KEY }}
      - uses: actions/github-script@v7
        env:
          REPORT: ${{ steps.investigate.outputs.report-path }}
        with:
          script: |
            const fs = require('fs');
            const report = fs.readFileSync(process.env.REPORT, 'utf8');
            await github.rest.issues.createComment({
              owner: context.repo.owner, repo: context.repo.repo,
              issue_number: context.payload.issue.number,
              body: '**BugTrail analysis**\n\n```\n' + report.slice(0, 28000) + '\n```',
            });
```

The action needs the repository's full history: without `fetch-depth: 0` the checkout is
shallow and there is nothing for blame to look at, so the report will have no lead.

Pass `base-url` and `model` inputs (and a `BUGTRAIL_API_KEY` secret) to enable the AI
note; without them the action is deterministic-only.

## Development

```bash
git clone https://github.com/GetBugTrail/BugTrail.git
cd bugtrail
uv sync                    # or: pip install -e ".[dev]"
uv run pytest              # or: python -m pytest
uv run ruff check .        # or: python -m ruff check .
```

To publish to PyPI (making `pip install getbugtrail` resolve to this package):

```bash
uv build                   # builds dist/getbugtrail-*.whl + sdist
uv publish                 # needs PYPI_TOKEN env var (pypi.org API token)
```

Published under the name `getbugtrail` (the bare name `bugtrail` is blocked on
PyPI by a similar-name rule against the existing `bug-trail`).

Layout: `src/bugtrail/` is the core (evidence graph, adapters, deterministic engine, AI
provider, CLI); `services/bugtrail-ai/` is the optional local-AI microservice;
`tests/fixtures/zoo/` holds the end-to-end bug scenarios used as both tests and showcase.

See `CONTRIBUTING.md` to add a language adapter or a bug-zoo scenario.

## License

MIT
