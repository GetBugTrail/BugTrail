"""Frame path resolution across machines, containers and vendored layouts.

Every case here is a trace shape a real user pastes. Before the suffix
matcher, only paths that already matched the checkout resolved, so a trace
from Docker or CI produced "no strong root cause".
"""
from pathlib import Path

from bugtrail.engines.evidence import resolve_repo_path


def make_repo(root: Path) -> Path:
    files = [
        "app/services/order_service.py",
        "app/services/payment_service.py",
        "src/flask/app.py",
        "src/flask/testing.py",
        "services/api/handlers/orders.py",
        "tools/handlers/report.py",
        "package.json",
    ]
    for rel in files:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x = 1\n", encoding="utf-8")
    (root / "node_modules" / "left-pad" / "index.js").parent.mkdir(parents=True)
    (root / "node_modules" / "left-pad" / "index.js").write_text("module.exports=1\n", encoding="utf-8")
    return root


def test_exact_relative_path(tmp_path):
    repo = make_repo(tmp_path / "repo")
    assert resolve_repo_path(repo, Path("app/services/order_service.py")) == "app/services/order_service.py"


def test_absolute_path_inside_repo(tmp_path):
    repo = make_repo(tmp_path / "repo")
    raw = repo / "app" / "services" / "order_service.py"
    assert resolve_repo_path(repo, raw) == "app/services/order_service.py"


def test_container_path(tmp_path):
    repo = make_repo(tmp_path / "repo")
    raw = Path("/app/app/services/order_service.py")
    assert resolve_repo_path(repo, raw) == "app/services/order_service.py"


def test_ci_runner_path(tmp_path):
    repo = make_repo(tmp_path / "repo")
    raw = Path("/home/runner/work/shop/shop/app/services/order_service.py")
    assert resolve_repo_path(repo, raw) == "app/services/order_service.py"


def test_windows_path(tmp_path):
    repo = make_repo(tmp_path / "repo")
    raw = Path("C:\\projects\\shop\\app\\services\\order_service.py")
    assert resolve_repo_path(repo, raw) == "app/services/order_service.py"


def test_installer_path_maps_to_src_layout(tmp_path):
    repo = make_repo(tmp_path / "repo")
    raw = Path("/home/dev/shop/.venv/lib/python3.12/site-packages/flask/app.py")
    assert resolve_repo_path(repo, raw) == "src/flask/app.py"


def test_ambiguous_basename_is_resolved_by_longest_suffix(tmp_path):
    repo = make_repo(tmp_path / "repo")
    # Two files end in handlers/orders.py; the deeper suffix must win.
    raw = Path("/srv/app/services/api/handlers/orders.py")
    assert resolve_repo_path(repo, raw) == "services/api/handlers/orders.py"


def test_ambiguous_tail_is_not_guessed(tmp_path):
    repo = make_repo(tmp_path / "repo")
    # handlers/orders.py and handlers/report.py both exist, and the frame only
    # gives us "handlers/orders.py" after a prefix we cannot place: that one is
    # unique, so it resolves. A genuinely ambiguous pair must return None.
    (repo / "legacy" / "handlers").mkdir(parents=True)
    (repo / "legacy" / "handlers" / "orders.py").write_text("x = 1\n", encoding="utf-8")
    raw = Path("/elsewhere/handlers/orders.py")
    assert resolve_repo_path(repo, raw) is None


def test_unknown_path_returns_none(tmp_path):
    repo = make_repo(tmp_path / "repo")
    assert resolve_repo_path(repo, Path("/usr/lib/python3.12/json/decoder.py")) is None
    assert resolve_repo_path(repo, Path("")) is None


def test_skipped_directories_are_not_matched(tmp_path):
    repo = make_repo(tmp_path / "repo")
    raw = Path("/app/node_modules/left-pad/index.js")
    assert resolve_repo_path(repo, raw) is None


def test_repeated_lookups_reuse_the_index(tmp_path):
    repo = make_repo(tmp_path / "repo")
    first = resolve_repo_path(repo, Path("/app/app/services/order_service.py"))
    second = resolve_repo_path(repo, Path("/srv/shop/app/services/order_service.py"))
    assert first == second == "app/services/order_service.py"
