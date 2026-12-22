"""The GitHub card and panel against recorded ``gh`` output on a fake machine."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from importlib.metadata import entry_points, version
from pathlib import Path

import jsonschema
import pytest
from referencing import Registry, Resource

import prakta_sdk
from prakta_plugin_github_prs import PrWatch, PullRequestPanel, PullRequestsCard
from prakta_plugin_github_prs.watch import (
    PR_LIST_FIELDS,
    STATE_FILE,
    comments_needed,
    fingerprint,
    format_pr_message,
    load_state,
    observe_pr,
    parse_repos,
    record_failure,
    record_success,
)

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures"
MANIFEST = HERE.parent / ".noeta-plugin" / "plugin.json"
EVENTS = json.loads((HERE.parents[2] / "schemas" / "events.schema.json").read_text())
SHAPE = jsonschema.Draft202012Validator(
    {"$ref": f"{EVENTS['$id']}#/$defs/Shape"},
    registry=Registry().with_resource(EVENTS["$id"], Resource.from_contents(EVENTS)),
)


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


@dataclass
class FakeProcess:
    id: str
    output: str
    code: int

    async def write(self, data: bytes | str) -> None:
        raise NotImplementedError

    async def close_stdin(self) -> None:
        return None

    async def lines(self, after_line: int = 0) -> AsyncIterator[prakta_sdk.Line]:
        for no, text in enumerate(self.output.splitlines(), start=1):
            if no > after_line:
                yield prakta_sdk.Line(no=no, text=text)

    async def stop(self, grace: float = 10.0) -> None:
        return None

    async def wait(self) -> int:
        return self.code


@dataclass
class FakeMachine:
    """Answers ``gh`` invocations from canned output, keyed by argv prefix."""

    answers: dict[tuple[str, ...], tuple[int, str]]
    id: str = "main"
    info: prakta_sdk.MachineInfo = field(
        default_factory=lambda: prakta_sdk.MachineInfo(id="main", name="main", daemon_version="")
    )
    calls: list[tuple[list[str], str | None, dict[str, str] | None]] = field(default_factory=list)

    async def spawn(
        self,
        argv: Sequence[str],
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        *,
        stdin: bool = True,
    ) -> prakta_sdk.Process:
        self.calls.append((list(argv), cwd, env))
        assert stdin is False
        for prefix, (code, output) in self.answers.items():
            if tuple(argv[: len(prefix)]) == prefix:
                return FakeProcess(id=str(len(self.calls)), output=output, code=code)
        raise AssertionError(f"unexpected command {argv}")

    async def reattach(self, process_id: str) -> prakta_sdk.Process:
        raise NotImplementedError

    async def read_file(self, path: str) -> str:
        raise NotImplementedError

    async def write_file(self, path: str, content: str) -> None:
        raise NotImplementedError

    async def list_dir(self, path: str) -> list[prakta_sdk.FileEntry]:
        raise NotImplementedError

    async def exists(self, path: str) -> bool:
        raise NotImplementedError

    async def git(self, args: Sequence[str], cwd: str) -> prakta_sdk.GitResult:
        raise NotImplementedError


def card_machine() -> FakeMachine:
    return FakeMachine(
        {
            ("gh", "search", "prs", "--review-requested=@me"): (
                0,
                fixture("search_review_requested.json"),
            ),
            ("gh", "search", "prs", "--author=@me"): (0, fixture("search_author.json")),
            ("gh", "pr", "view", "https://github.com/acme/relaydesk/pull/41"): (
                0,
                fixture("view_checks_41.json"),
            ),
            ("gh", "pr", "view", "https://github.com/acme/noeta-plugins/pull/12"): (
                0,
                "a warning on stderr\n" + fixture("view_checks_12.json"),
            ),
        }
    )


async def test_card_lists_prs_waiting_for_you_with_their_checks() -> None:
    machine = card_machine()
    ctx = prakta_sdk.PluginContext(
        name="github_prs", settings={"repos": "", "limit": 10}, machine=machine
    )

    shape = await PullRequestsCard().data(ctx)

    assert isinstance(shape, prakta_sdk.Rows)
    SHAPE.validate(prakta_sdk.to_json(shape))
    assert shape.rows == (
        prakta_sdk.Row(
            text="#41 转发层重试改成退避",
            sub="等你评审",
            aside="relaydesk　检查过了",
            href="https://github.com/acme/relaydesk/pull/41",
        ),
        prakta_sdk.Row(
            text="#12 chat-approvals: buttons",
            aside="noeta-plugins　检查在跑",
            href="https://github.com/acme/noeta-plugins/pull/12",
        ),
    )
    search, _, _, _ = machine.calls
    argv, cwd, env = search
    assert argv[:4] == ["gh", "search", "prs", "--review-requested=@me"]
    assert cwd is None
    assert env is not None and env["GH_PROMPT_DISABLED"] == "1"


async def test_card_scopes_to_configured_repos_and_limit() -> None:
    machine = card_machine()
    settings = {"repos": "acme/relaydesk\nacme/noeta-plugins", "limit": 1}
    ctx = prakta_sdk.PluginContext(name="github_prs", settings=settings, machine=machine)

    shape = await PullRequestsCard().data(ctx)

    assert isinstance(shape, prakta_sdk.Rows)
    assert [row.text for row in shape.rows] == ["#41 转发层重试改成退避"]
    argv = machine.calls[0][0]
    assert argv[-6:] == ["--limit", "1", "--repo", "acme/relaydesk", "--repo", "acme/noeta-plugins"]


async def test_card_without_a_machine_or_with_gh_failing_raises() -> None:
    with pytest.raises(RuntimeError, match="no machine"):
        await PullRequestsCard().data(prakta_sdk.PluginContext(name="github_prs"))
    failing = FakeMachine(
        {("gh",): (4, "To get started with GitHub CLI, please run: gh auth login")}
    )
    ctx = prakta_sdk.PluginContext(name="github_prs", machine=failing)
    with pytest.raises(RuntimeError, match="exited 4: To get started"):
        await PullRequestsCard().data(ctx)


def branch_target(machine: FakeMachine) -> prakta_sdk.PanelTarget:
    return prakta_sdk.PanelTarget(
        kind="branch",
        id="relaydesk/fix-502",
        machine=machine,
        path="/work/relaydesk/fix-502",
        branch="fix-502",
        base="main",
    )


async def test_panel_shows_the_branch_pr_review_and_checks() -> None:
    machine = FakeMachine(
        {("gh", "pr", "view", "fix-502"): (0, fixture("view_branch_fix-502.json"))}
    )

    shape = await PullRequestPanel().data(
        prakta_sdk.PluginContext(name="github_prs"), branch_target(machine)
    )

    assert isinstance(shape, prakta_sdk.Rows)
    SHAPE.validate(prakta_sdk.to_json(shape))
    assert shape.title == "#41 转发层重试改成退避"
    assert [(r.text, r.aside) for r in shape.rows] == [
        ("状态", "开着"),
        ("fix-502 → main", ""),
        ("评审", "通过了"),
        ("make check", "过了"),
        ("lint", "没过"),
    ]
    assert shape.rows[0].href == "https://github.com/acme/relaydesk/pull/41"
    assert machine.calls[0][1] == "/work/relaydesk/fix-502"


async def test_panel_for_a_branch_without_a_pr() -> None:
    machine = FakeMachine({("gh",): (1, 'no pull requests found for branch "fix-502"')})
    shape = await PullRequestPanel().data(
        prakta_sdk.PluginContext(name="github_prs"), branch_target(machine)
    )
    assert shape == prakta_sdk.Rows(title="这个分支还没有 PR")


def watch_pr(state: str = "SUCCESS", decision: str = "", updated: str = "1") -> dict:
    return {
        "number": 7,
        "title": "Fix watch",
        "url": "https://github.com/acme/widgets/pull/7",
        "headRefName": "fix-watch",
        "baseRefName": "main",
        "isDraft": False,
        "reviewDecision": decision,
        "updatedAt": updated,
        "statusCheckRollup": [
            {"__typename": "StatusContext", "state": state, "context": "CI / test"}
        ],
    }


def test_watch_baseline_check_and_review_transitions() -> None:
    pr = watch_pr()
    events, baseline = observe_pr(pr)
    assert events == []

    pr = watch_pr("FAILURE", updated="2")
    events, failing = observe_pr(pr, baseline)
    assert [event.kind for event in events] == ["checks"]
    assert "CI / test" in events[0].text
    assert events[0].fingerprint == fingerprint("checks", ["CI / test"])

    assert observe_pr(pr, failing)[0] == []
    recovered = watch_pr("SUCCESS", updated="3")
    events, recovered_state = observe_pr(recovered, failing)
    assert events == []
    failed_again = watch_pr("FAILURE", updated="4")
    assert [event.kind for event in observe_pr(failed_again, recovered_state)[0]] == ["checks"]

    requested = watch_pr(decision="CHANGES_REQUESTED", updated="5")
    events, review_state = observe_pr(requested, recovered_state)
    assert [event.kind for event in events] == ["review"]
    assert observe_pr(requested, review_state)[0] == []
    approved = watch_pr(decision="APPROVED", updated="6")
    _, approved_state = observe_pr(approved, review_state)
    requested_again = watch_pr(decision="CHANGES_REQUESTED", updated="7")
    assert [event.kind for event in observe_pr(requested_again, approved_state)[0]] == ["review"]


def test_watch_comment_baseline_new_comment_and_message_format() -> None:
    pr = watch_pr("FAILURE")
    details = {
        "comments": [{"id": "c1", "author": {"login": "alice"}, "body": "old comment"}],
        "reviews": [],
    }
    _, baseline = observe_pr(pr, details=details)
    assert baseline["comments_initialized"] is True

    assert observe_pr(pr, baseline, details)[0] == []
    assert comments_needed(pr, baseline) is False
    changed = watch_pr(updated="2")
    assert comments_needed(changed, baseline) is True
    _, failed_view = observe_pr(changed, baseline, comments_requested=True)
    assert comments_needed(changed, failed_view) is True
    _, fetched = observe_pr(changed, failed_view, details, comments_requested=True)
    assert comments_needed(changed, fetched) is False
    details["comments"].append(
        {
            "id": "c2",
            "author": {"login": "bob"},
            "body": "Please add a regression test.\nSecond line.",
        }
    )
    details["comments"].append(
        {
            "id": "self",
            "viewerDidAuthor": True,
            "author": {"login": "me"},
            "body": "my own reply",
        }
    )
    events, _ = observe_pr(pr, baseline, details)
    assert len(events) == 1
    assert events[0].kind == "comment"
    assert "bob" in events[0].text and "regression test. Second line." in events[0].text

    message = format_pr_message("acme/widgets", pr, events)
    for expected in (
        "acme/widgets #7",
        "Fix watch",
        pr["url"],
        "fix-watch → main",
        "regression test",
        "决定是否派 Agent",
    ):
        assert expected in message


def test_watch_error_episode_is_alerted_once_until_success() -> None:
    state: dict = {}
    assert record_failure(state, "repo:acme/widgets", "not logged in") is True
    assert record_failure(state, "repo:acme/widgets", "not logged in") is False
    assert state["errors"]["repo:acme/widgets"]["consecutive"] == 2
    record_success(state, "repo:acme/widgets")
    assert record_failure(state, "repo:acme/widgets", "not logged in") is True


def test_watch_repo_settings_accept_text_and_lists() -> None:
    assert parse_repos(" acme/a,\nacme/b\nacme/a, other/c ") == [
        "acme/a",
        "acme/b",
        "other/c",
    ]
    assert parse_repos(["acme/a", " acme/b "]) == ["acme/a", "acme/b"]
    assert parse_repos(None) == []


async def test_watch_job_persists_baseline_and_only_wakes_on_transition(
    tmp_path: Path,
) -> None:
    pr = watch_pr()
    url = ("gh", "pr", "list")
    machine = FakeMachine({url: (0, json.dumps([pr]))})
    sent: list[tuple[str, str]] = []

    async def messenger(text: str, agent_id: str) -> None:
        sent.append((text, agent_id))

    ctx = prakta_sdk.PluginContext(
        name="github_prs",
        settings={"repos": "acme/widgets", "agent_id": "worker-a"},
        data_dir=str(tmp_path),
        machine=machine,
        messenger=messenger,
    )
    await PrWatch().run(ctx)
    assert sent == []
    assert (tmp_path / STATE_FILE).exists()

    pr = watch_pr("FAILURE", updated="2")
    machine.answers[url] = (0, json.dumps([pr]))
    await PrWatch().run(ctx)
    assert len(sent) == 1
    assert sent[0][1] == "worker-a"
    assert "CI / test" in sent[0][0]

    await PrWatch().run(ctx)
    assert len(sent) == 1
    state = load_state(tmp_path / STATE_FILE)
    assert state["prs"]["acme/widgets#7"]["checks"] == "failed"
    argv = machine.calls[0][0]
    assert argv[:6] == ["gh", "pr", "list", "--repo", "acme/widgets", "--state"]
    assert PR_LIST_FIELDS in argv


async def test_watch_job_gh_failure_does_not_repeat_every_poll(tmp_path: Path) -> None:
    prefix = ("gh", "pr", "list")
    machine = FakeMachine({prefix: (4, "please run gh auth login")})
    sent: list[tuple[str, str]] = []

    async def messenger(text: str, agent_id: str) -> None:
        sent.append((text, agent_id))

    ctx = prakta_sdk.PluginContext(
        name="github_prs",
        settings={"repos": "acme/widgets"},
        data_dir=str(tmp_path),
        machine=machine,
        messenger=messenger,
    )
    await PrWatch().run(ctx)
    await PrWatch().run(ctx)
    assert len(sent) == 1
    assert "gh auth login" in sent[0][0]
    assert sent[0][1] == ""

    machine.answers[prefix] = (0, "[]")
    await PrWatch().run(ctx)
    machine.answers[prefix] = (4, "please run gh auth login")
    await PrWatch().run(ctx)
    assert len(sent) == 2


async def test_watch_job_fetches_comments_only_when_enabled_and_active(
    tmp_path: Path,
) -> None:
    pr = watch_pr()
    url = pr["url"]
    list_prefix = ("gh", "pr", "list")
    view_prefix = ("gh", "pr", "view", url)
    details = {"comments": [{"id": "c1", "body": "baseline"}], "reviews": []}
    machine = FakeMachine(
        {
            list_prefix: (0, json.dumps([pr])),
            view_prefix: (0, json.dumps(details)),
        }
    )
    sent: list[tuple[str, str]] = []

    async def messenger(text: str, agent_id: str) -> None:
        sent.append((text, agent_id))

    ctx = prakta_sdk.PluginContext(
        name="github_prs",
        settings={"repos": "acme/widgets", "include_comments": True},
        data_dir=str(tmp_path),
        machine=machine,
        messenger=messenger,
    )
    await PrWatch().run(ctx)
    assert sum(call[0][1:3] == ["pr", "view"] for call in machine.calls) == 1
    await PrWatch().run(ctx)
    assert sum(call[0][1:3] == ["pr", "view"] for call in machine.calls) == 1
    assert sent == []

    pr = watch_pr(updated="2")
    machine.answers[list_prefix] = (0, json.dumps([pr]))
    details["comments"].append({"id": "c2", "author": {"login": "eve"}, "body": "new evidence"})
    # FakeMachine snapshots answers as canned strings, as a real gh process
    # would emit fresh output for each invocation.
    machine.answers[view_prefix] = (0, json.dumps(details))
    await PrWatch().run(ctx)
    assert len(sent) == 1
    assert "new evidence" in sent[0][0]


def test_entry_points_and_manifest() -> None:
    (card,) = entry_points(group=prakta_sdk.ENTRY_CARDS, name="pr")
    (panel,) = entry_points(group=prakta_sdk.ENTRY_PANELS, name="pr")
    (job,) = entry_points(group=prakta_sdk.ENTRY_JOBS, name="pr_watch")
    assert card.load() is PullRequestsCard
    assert panel.load() is PullRequestPanel
    assert job.load() is PrWatch
    assert PrWatch.name == "pr_watch"
    assert PrWatch.title == "Watch GitHub PR checks"
    assert PrWatch.default_schedule == "*/2 * * * *"
    manifest = json.loads(MANIFEST.read_text())
    assert manifest["name"] == "github_prs"
    assert manifest["version"] == version("prakta-plugin-github-prs")
    assert manifest["api"] == prakta_sdk.API
    settings = {item["key"]: item for item in manifest["settings"]}
    assert settings["repos"]["type"] == "text"
    assert settings["agent_id"]["default"] == ""
    assert settings["include_comments"]["type"] == "boolean"
    assert settings["include_comments"]["default"] is False
