"""BugTrail CLI — kept intentionally tiny."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import typer

from bugtrail import __version__
from bugtrail.adapters.git import GitAdapter
from bugtrail.config import load_config, write_default_config
from bugtrail.credentials import PROVIDERS, clear_key, credentials_path, mask, resolve_key, set_key
from bugtrail.demo import run_demo
from bugtrail.engines.hotspots import rank_hotspots
from bugtrail.engines.hotspots import render as render_hotspots
from bugtrail.engines.impact import impacted_tests
from bugtrail.engines.impact import render as render_impact
from bugtrail.investigation.pipeline import run_investigation
from bugtrail.investigation.report import render_cost_summary, render_report
from bugtrail.review import review as run_review
from bugtrail.storage import Storage
from bugtrail.study import render as render_study
from bugtrail.study import run_study
from bugtrail.ui import render_review_terminal


def _enable_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):  # pragma: no cover - not always writable
            pass


_enable_utf8()

app = typer.Typer(
    add_completion=False,
    help="Find the likely root cause of bugs with evidence.",
    no_args_is_help=True,
)


def _version_callback(value: bool) -> None:
    if value:
        print(f"bugtrail {__version__}")
        raise typer.Exit()


@app.callback()
def _main(
    version: bool = typer.Option(False, "--version", callback=_version_callback, is_eager=True),
    no_color: bool = typer.Option(False, "--no-color", help="Plain output, no colour or boxes."),
) -> None:  # pragma: no cover - trivial
    from bugtrail import ui

    ui.configure(no_color=no_color)


@app.command()
def demo(
    keep: bool = typer.Option(False, "--keep", help="Keep the generated demo repository on disk."),
) -> None:
    """See BugTrail solve a bug in a throwaway repository."""
    print(run_demo(keep=keep))


@app.command()
def init(
    model: str = typer.Option("", help="Default AI model (e.g. gpt-4o-mini, llama-3.1-8b-instant)."),
    base_url: str = typer.Option(
        "", help="OpenAI-compatible endpoint (e.g. https://api.openai.com/v1, http://localhost:11434/v1)."
    ),
) -> None:
    """Initialize BugTrail in the current project."""
    root = _repo_root()
    config_path = write_default_config(root)
    if model or base_url:
        _patch_config(config_path, model=model or None, base_url=base_url or None)
    (root / ".bugtrail").mkdir(exist_ok=True)
    print(f"BugTrail initialized in {root}")
    print(f"Config: {config_path}")
    print("Set BUGTRAIL_API_KEY in your environment to enable AI (or use a local/Ollama endpoint for $0).")


@app.command()
def investigate(
    error: Path | None = typer.Option(
        None, "--error", "-e", help="Path to a file containing the stack trace / error."
    ),
    commit: str | None = typer.Option(
        None, "--commit", "-c", help="Investigate around a specific commit instead of an error."
    ),
    window: int | None = typer.Option(
        None, "--window", "-w", help="Recent-commit scan depth (default 20)."
    ),
    all_history: bool = typer.Option(
        False, "--all", help="Deep scan: skip the recent-commit loop and scan each frame file's full history."
    ),
    no_ai: bool = typer.Option(False, "--no-ai", help="Force deterministic-only mode."),
) -> None:
    """Investigate a bug: collect evidence, build a graph, rank root causes."""
    root = _repo_root()
    git = GitAdapter.discover(_cwd())
    if not git.available:
        print(
            "Warning: no Git repository or commit history found — evidence is limited to the trace itself.",
            file=sys.stderr,
        )
    error_text = _read_error_text(error)
    commit_window = -1 if all_history else (window or 20)

    try:
        config = load_config(root)
        session = run_investigation(
            repo_root=root,
            error_text=error_text,
            commit_ref=commit,
            config=config,
            git=git or GitAdapter(root),
            allow_ai=not no_ai,
            commit_window=commit_window,
        )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise typer.Exit(1) from exc

    path = Storage(root).save(session)
    signature = Storage.error_signature(session)
    recurrence = Storage(root).find_similar(signature, exclude_id=session.id)
    if recurrence:
        session = session.model_copy(update={"recurrence": recurrence})
        Storage(root).save(session)
    print(render_report(session))
    state = getattr(session, "ai_state", "") or ""
    if not no_ai and state == "no_key":
        print(
            "\nNo AI key on this machine, so the AI summary was skipped. The ranking above is "
            "complete without it.\nTo add one: bugtrail config set-key --provider groq "
            "(then: bugtrail init --base-url https://api.groq.com/openai/v1 "
            "--model llama-3.1-8b-instant)",
            file=sys.stderr,
        )
    elif not no_ai and state == "unreachable":
        print(
            "\nThe AI endpoint could not be reached, so no summary was written. The ranking is "
            "unaffected.\nCheck base_url and model in bugtrail.toml, or point them at a local "
            "OpenAI-compatible endpoint such as http://localhost:11434/v1",
            file=sys.stderr,
        )
    print(f"\nSession saved to {path}")


@app.command()
def recent(
    n: int = typer.Option(10, "--n", "--limit", help="How many commits to list."),
) -> None:
    """Show the last N commits as a deploy-time change checklist."""
    git = GitAdapter.discover(_cwd())
    if not git.available:
        print("Error: not inside a git repository.", file=sys.stderr)
        raise typer.Exit(1)
    for info in git.recent_commits(n):
        if len(info.get("parents") or []) > 1:
            print(f"{info['date'][:10]}  {info['sha'][:8]}  merge  {info['message'][:60]}")
            continue
        files = len(git.changed_files(info["sha"]))
        flags = ""
        if git.is_whitespace_only(info["sha"]):
            flags = "  (cosmetic)"
        print(f"{info['date'][:10]}  {info['sha'][:8]}  {files:>3} files{flags}  {info['message'][:60]}")


@app.command()
def report(
    session_id: str | None = typer.Argument(None, help="Session id (defaults to the latest)."),
) -> None:
    """Display a saved investigation report."""
    root = _repo_root()
    try:
        session = Storage(root).load(session_id)
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise typer.Exit(1) from exc
    print(render_report(session))


@app.command()
def history(limit: int = typer.Option(20, "--limit", help="How many sessions to list.")) -> None:
    """List past investigations, newest first."""
    root = _repo_root()
    items = Storage(root).history(limit)
    if not items:
        print("No investigations recorded yet. Run `bugtrail investigate` first.")
        return
    for item in items:
        exc = item["exception_name"] or "(change overview)"
        top = item["top_commit"] or ""
        confidence = f"  {item['top_confidence'] * 100:.0f}%" if item["top_confidence"] else ""
        print(f"{item['created_at']}  {exc:<28} {top[:60]}{confidence}")
        print(f"      {item['id']}  {item['repo_root']}")


config_app = typer.Typer(help="Manage the optional AI key on this machine.", add_completion=False)
app.add_typer(config_app, name="config")


@config_app.command("set-key")
def config_set_key(
    provider: str = typer.Option(..., "--provider", help="groq, gemini or openrouter."),
) -> None:
    """Store an API key for the optional AI step. It never enters the repository."""
    import getpass

    if provider not in PROVIDERS:
        print(f"Error: unknown provider {provider!r}. Choose groq, gemini or openrouter.", file=sys.stderr)
        raise typer.Exit(1)
    key = getpass.getpass(f"{provider} API key (input hidden): ").strip()
    if not key:
        print("Error: no key entered, nothing saved.", file=sys.stderr)
        raise typer.Exit(1)
    path = set_key(provider, key)
    print(f"Saved {provider} key to {path} (mode 600, outside the repository).")
    print(f"Point BugTrail at it with: bugtrail init --base-url {PROVIDERS[provider]['base_url']} "
          f"--model {PROVIDERS[provider]['model']}")


@config_app.command("show")
def config_show() -> None:
    """Show which providers have a key on this machine, masked."""
    for name, info in PROVIDERS.items():
        key, source = resolve_key(info["env"], name)
        print(f"{name:<11} {mask(key):<16} {source}")
    generic, generic_source = resolve_key()
    print(f"\nany provider  {mask(generic):<16} {generic_source}")
    print("\nThe key is read only when the AI step runs. With no key, every deterministic "
          "command still works and the report says the AI summary was skipped.")


@config_app.command("clear-key")
def config_clear_key(provider: str = typer.Option(..., "--provider")) -> None:
    """Remove a stored key."""
    if clear_key(provider):
        print(f"Removed the {provider} key from {credentials_path()}.")
    else:
        print(f"No stored {provider} key to remove.", file=sys.stderr)


@app.command()
def review(
    base: str = typer.Option("origin/main", "--base", help="Base revision of the pull request."),
    head: str = typer.Option("HEAD", "--head", help="Head revision."),
    coverage: Path | None = typer.Option(None, "--coverage", help="Cobertura XML for changed-line coverage."),
    hotspot_since: str | None = typer.Option(None, "--hotspot-since", help="Window for the hotspot history."),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable output."),
    as_markdown: bool = typer.Option(False, "--markdown", help="Render the pull-request comment."),
    no_color: bool = typer.Option(False, "--no-color", help="Plain output, no colour or boxes."),
) -> None:
    """Risk signals for a pull request, computed from the diff."""
    from bugtrail import ui as _ui

    _ui.configure(no_color=no_color)
    repo = _repo_root()
    result = run_review(repo, base, head, coverage_file=coverage, hotspot_since=hotspot_since)
    if as_json:
        import json

        print(json.dumps({
            "base": result.base,
            "head": result.head,
            "flagged": [{"path": f.path, "score": f.score, "reasons": f.reasons} for f in result.flagged],
            "tests": result.tests,
            "total_tests": result.total_tests,
            "coverage": result.coverage,
            "uncovered_changed": result.uncovered_changed,
            "not_checked": result.not_checked,
        }, indent=2))
        return
    if as_markdown:
        from bugtrail.review import render_markdown

        print(render_markdown(result))
        return
    print(render_review_terminal(result))


@app.command()
def impacted(
    since: str = typer.Option("HEAD~1", "--since", help="Base revision, e.g. origin/main or a sha."),
    until: str = typer.Option("HEAD", "--until", help="Head revision."),
    file: list[str] = typer.Option(None, "--file", help="Changed files, instead of a git range."),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable output."),
    no_color: bool = typer.Option(False, "--no-color", help="Plain output, no colour or boxes."),
) -> None:
    """List the test files a change touches, by import reachability."""
    from bugtrail import ui as _ui

    _ui.configure(no_color=no_color)
    repo = _repo_root()
    if file:
        changed = list(file)
    else:
        out = subprocess.run(
            ["git", "-C", str(repo), "diff", "--name-only", f"{since}...{until}"],
            capture_output=True, text=True,
        ).stdout
        changed = [line for line in out.splitlines() if line.strip()]
    impact = impacted_tests(repo, changed)
    if as_json:
        import json

        print(json.dumps({
            "changed": impact.changed,
            "tests": impact.tests,
            "total_tests": impact.total_tests,
            "fraction": round(impact.fraction, 4),
            "reasons": impact.reasons,
        }, indent=2))
        return
    print(render_impact(impact))


@app.command()
def study(
    corpus: Path = typer.Option(Path("docs/study/corpus-accuracy.json"), "--corpus", help="Corpus file to replay."),
    cache: Path = typer.Option(Path.home() / ".bugtrail" / "corpus", "--cache", help="Where cloned repositories live."),
    case: list[str] = typer.Option(None, "--case", help="Only run these case ids (repeatable)."),
    slice_name: str | None = typer.Option(
        None, "--slice", help="Only run cases from this slice, e.g. frame-in-repo."
    ),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable output."),
    min_file3: float | None = typer.Option(None, "--min-file3", help="Fail if file@3 drops below this rate."),
    min_hit3: float | None = typer.Option(None, "--min-hit3", help="Fail if hit@3 drops below this rate."),
    no_color: bool = typer.Option(False, "--no-color", help="Plain output, no colour or boxes."),
) -> None:
    """Replay a corpus of known bugs and report the measured hit rates."""
    from bugtrail import ui as _ui

    _ui.configure(no_color=no_color)
    if not Path(corpus).exists():
        print(f"Error: no corpus at {corpus}", file=sys.stderr)
        raise typer.Exit(1)
    summary = run_study(Path(corpus), Path(cache), case or None, slice_name)
    if as_json:
        import json

        print(json.dumps(summary, indent=2))
    else:
        print(render_study(summary))
    failed = False
    if min_file3 is not None and summary["file@3"] < min_file3:
        print(f"Error: file@3 {summary['file@3']:.2f} is below the published {min_file3:.2f}", file=sys.stderr)
        failed = True
    if min_hit3 is not None and summary["hit@3"] < min_hit3:
        print(f"Error: hit@3 {summary['hit@3']:.2f} is below the published {min_hit3:.2f}", file=sys.stderr)
        failed = True
    if summary["errors"]:
        print(f"Error: {len(summary['errors'])} case(s) could not run", file=sys.stderr)
        failed = True
    if failed:
        raise typer.Exit(1)


@app.command()
def hotspots(
    since: str | None = typer.Option(None, "--since", help="Only commits after this date, e.g. 2025-01-01."),
    until: str | None = typer.Option(None, "--until", help="Only commits before this date."),
    top: int = typer.Option(15, "--top", help="How many files to show."),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable output."),
    no_color: bool = typer.Option(False, "--no-color", help="Plain output, no colour or boxes."),
) -> None:
    """Rank the files where bug fixes keep landing."""
    from bugtrail import ui as _ui

    _ui.configure(no_color=no_color)
    repo = _git_root()
    if repo is None:
        print("Error: not inside a git repository.", file=sys.stderr)
        raise typer.Exit(1)
    stats = rank_hotspots(repo, since=since, until=until, top=top)
    if as_json:
        import json

        print(json.dumps([
            {
                "path": s.path,
                "score": s.score,
                "fixes": s.fixes,
                "commits": s.commits,
                "fix_ratio": round(s.fix_ratio, 3),
                "branches": s.branches,
                "lines": s.lines,
                "churn": s.churn,
                "last_fix_days": round(s.last_fix_days, 1) if s.last_fix_days is not None else None,
                "parts": {k: round(v, 4) for k, v in s.parts.items()},
            }
            for s in stats
        ], indent=2))
        return
    print(render_hotspots(stats, since=since, until=until))


@app.command()
def cost() -> None:
    """Show the cost ledger aggregated across all investigations."""
    root = _repo_root()
    summary = Storage(root).cost_summary()
    print(render_cost_summary(summary))


# -- helpers -------------------------------------------------------------
def _cwd() -> Path:
    return Path.cwd()


def _git_root() -> Path | None:
    return GitAdapter.discover(_cwd()).repo_root


def _repo_root() -> Path:
    return _git_root() or _cwd()


def _read_error_text(error: Path | None) -> str:
    if error is not None:
        if not error.exists():
            raise typer.BadParameter(f"File not found: {error}")
        return error.read_text(encoding="utf-8", errors="replace")
    if not sys.stdin.isatty():
        return sys.stdin.read()
    return ""


def _patch_config(config_path: Path, *, model: str | None, base_url: str | None) -> None:
    content = config_path.read_text(encoding="utf-8")
    if base_url:
        content = content.replace('base_url = "https://api.openai.com/v1"', f'base_url = "{base_url}"')
    if model:
        content = content.replace('model = "gpt-4o-mini"', f'model = "{model}"')
    config_path.write_text(content, encoding="utf-8")
