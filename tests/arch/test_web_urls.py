import re
from pathlib import Path
from textwrap import dedent

REPO = Path(__file__).resolve().parents[2]
SHELL_SOURCE = "web/shell/src"
SOURCE_SUFFIXES = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"}

# Exceptions to the /api rule: (path from the repo root, URL literal as written), each with a
# comment saying why the shell must reach that URL directly.
URL_ALLOW_LIST: frozenset[tuple[str, str]] = frozenset()

# Only literal URLs are checked; a URL built elsewhere and passed as a variable is not.
CALL = re.compile(
    r"""\b(?:fetch|new\s+(?:WebSocket|EventSource))\s*\(\s*"""
    r"""(?P<quote>['"`])(?P<url>(?:\\.|(?!(?P=quote)).)*)(?P=quote)""",
    re.DOTALL,
)
API_URL = re.compile(r"/api(?:$|[/?#]|\$\{)")


def url_violations(root: Path, allow: frozenset[tuple[str, str]] = URL_ALLOW_LIST) -> list[str]:
    violations = []
    sources = (root / SHELL_SOURCE).rglob("*")
    for path in sorted(p for p in sources if p.suffix in SOURCE_SUFFIXES and p.is_file()):
        text = path.read_text()
        relative = path.relative_to(root).as_posix()
        for match in CALL.finditer(text):
            url = match["url"]
            if API_URL.match(url) or (relative, url) in allow:
                continue
            line = text.count("\n", 0, match.start()) + 1
            violations.append(f"{relative}:{line}: {url!r} does not start with /api")
    return violations


def test_shell_calls_only_api() -> None:
    assert (REPO / SHELL_SOURCE).is_dir()
    assert url_violations(REPO) == []


def test_shell_calls_only_api_caught(tmp_path: Path) -> None:
    source = tmp_path / SHELL_SOURCE / "client.ts"
    source.parent.mkdir(parents=True)
    source.write_text(
        dedent(
            """\
            fetch("/api/health");
            fetch(`/api/tasks/${id}`);
            new WebSocket("/api/ws");
            new EventSource('/api/events?after=1');
            fetch(`/api${path}`);
            fetch(url);
            fetch("https://cdn.example.com/allowed.json");
            fetch("https://example.com/x");
            window.fetch("/health");
            new WebSocket(`ws://${location.host}/api/ws`);
            new EventSource("/apix");
            fetch(`${base}/api/x`);
            """
        )
    )
    allow = frozenset({("web/shell/src/client.ts", "https://cdn.example.com/allowed.json")})

    violations = url_violations(tmp_path, allow)

    assert [found.split(": ")[0] for found in violations] == [
        f"web/shell/src/client.ts:{line}" for line in range(8, 13)
    ]
