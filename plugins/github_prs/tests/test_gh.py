# ruff: noqa: RUF001
"""The GitHub plugin against recorded ``gh`` output on a fake machine."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from importlib.metadata import entry_points, version
from pathlib import Path

import jsonschema
import pytest
from referencing import Registry, Resource

import prakta_sdk
from prakta_plugin_github_prs import (
    PrWatch,
    branch_pull_request,
    check,
    comment,
    merge,
    pull_requests,
    rerun,
)
from prakta_plugin_github_prs.watch import (
    PR_LIST_FIELDS,
    STATE_FILE,
    comments_needed,
    fingerprint,
    load_state,
    observe_pr,
    parse_repos,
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


HOME = prakta_sdk.ViewTarget(place="home")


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


async def test_the_list_lists_prs_waiting_for_you_with_their_checks() -> None:
    machine = card_machine()
    ctx = prakta_sdk.PluginContext(
        name="github_prs", settings={"repos": "", "limit": 10}, machine=machine
    )

    shape = await pull_requests(ctx, HOME)

    assert isinstance(shape, prakta_sdk.Rows)
    SHAPE.validate(prakta_sdk.to_json(shape))
    assert shape.rows == (
        prakta_sdk.Row(
            text="#41 转发层重试改成退避",
            sub="relaydesk，待你评审",
            aside="检查通过",
            tone="good",
            href="https://github.com/acme/relaydesk/pull/41",
            actions=(
                prakta_sdk.Button("merge", {"pr": "https://github.com/acme/relaydesk/pull/41"}),
            ),
        ),
        prakta_sdk.Row(
            text="#12 chat-approvals: buttons",
            sub="noeta-plugins",
            aside="检查运行中",
            tone="wait",
            href="https://github.com/acme/noeta-plugins/pull/12",
            actions=(
                prakta_sdk.Button("merge", {"pr": "https://github.com/acme/noeta-plugins/pull/12"}),
            ),
        ),
    )
    search, _, _, _ = machine.calls
    argv, cwd, env = search
    assert argv[:4] == ["gh", "search", "prs", "--review-requested=@me"]
    assert cwd is None
    assert env is not None and env["GH_PROMPT_DISABLED"] == "1"


async def test_the_list_scopes_to_configured_repos_and_limit() -> None:
    machine = card_machine()
    settings = {"repos": "acme/relaydesk\nacme/noeta-plugins", "limit": 1}
    ctx = prakta_sdk.PluginContext(name="github_prs", settings=settings, machine=machine)

    shape = await pull_requests(ctx, HOME)

    assert isinstance(shape, prakta_sdk.Rows)
    assert [row.text for row in shape.rows] == ["#41 转发层重试改成退避"]
    argv = machine.calls[0][0]
    assert argv[-6:] == ["--limit", "1", "--repo", "acme/relaydesk", "--repo", "acme/noeta-plugins"]


async def test_the_list_without_a_machine_or_with_gh_failing_raises() -> None:
    with pytest.raises(RuntimeError, match="主机器离线"):
        await pull_requests(prakta_sdk.PluginContext(name="github_prs"), HOME)
    failing = FakeMachine(
        {("gh",): (4, "To get started with GitHub CLI, please run: gh auth login")}
    )
    ctx = prakta_sdk.PluginContext(name="github_prs", machine=failing)
    with pytest.raises(RuntimeError, match="gh auth login"):
        await pull_requests(ctx, HOME)


def branch_target(machine: FakeMachine) -> prakta_sdk.ViewTarget:
    return prakta_sdk.ViewTarget(
        machine=machine,
        path="/work/relaydesk/fix-502",
        branch="fix-502",
        base="main",
    )


async def test_the_branch_view_shows_the_branch_pr_review_and_checks() -> None:
    machine = FakeMachine(
        {("gh", "pr", "view", "fix-502"): (0, fixture("view_branch_fix-502.json"))}
    )

    shape = await branch_pull_request(
        prakta_sdk.PluginContext(name="github_prs"), branch_target(machine)
    )

    assert isinstance(shape, prakta_sdk.Facts)
    SHAPE.validate(prakta_sdk.to_json(shape))
    assert shape.title == "#41 转发层重试改成退避"
    assert [(f.label, f.value) for f in shape.items] == [
        ("状态", "打开"),
        ("分支", "fix-502 → main"),
        ("评审", "已批准"),
        ("make check", "通过"),
        ("lint", "未通过"),
    ]
    assert shape.items[0].href == "https://github.com/acme/relaydesk/pull/41"
    assert [b.action for b in shape.actions] == ["rerun"]
    assert machine.calls[0][1] == "/work/relaydesk/fix-502"


async def test_the_branch_view_for_a_branch_without_a_pr() -> None:
    machine = FakeMachine({("gh",): (1, 'no pull requests found for branch "fix-502"')})
    shape = await branch_pull_request(
        prakta_sdk.PluginContext(name="github_prs"), branch_target(machine)
    )
    assert shape == prakta_sdk.Facts(title="当前分支没有 PR")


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
    assert [event.kind for event in events] == ["checks_failed"]
    assert "CI / test" in events[0].text
    assert events[0].fingerprint == fingerprint("checks", ["CI / test"])

    assert observe_pr(pr, failing)[0] == []
    recovered = watch_pr("SUCCESS", updated="3")
    events, recovered_state = observe_pr(recovered, failing)
    assert events == []
    failed_again = watch_pr("FAILURE", updated="4")
    assert [event.kind for event in observe_pr(failed_again, recovered_state)[0]] == [
        "checks_failed"
    ]

    requested = watch_pr(decision="CHANGES_REQUESTED", updated="5")
    events, review_state = observe_pr(requested, recovered_state)
    assert [event.kind for event in events] == ["changes_requested"]
    assert observe_pr(requested, review_state)[0] == []
    approved = watch_pr(decision="APPROVED", updated="6")
    _, approved_state = observe_pr(approved, review_state)
    requested_again = watch_pr(decision="CHANGES_REQUESTED", updated="7")
    assert [event.kind for event in observe_pr(requested_again, approved_state)[0]] == [
        "changes_requested"
    ]


def test_watch_comment_baseline_and_new_comment() -> None:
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


def test_watch_repo_settings_accept_text_and_lists() -> None:
    assert parse_repos(" acme/a,\nacme/b\nacme/a, other/c ") == [
        "acme/a",
        "acme/b",
        "other/c",
    ]
    assert parse_repos(["acme/a", " acme/b "]) == ["acme/a", "acme/b"]
    assert parse_repos(None) == []


@dataclass
class Watched:
    """The watch job against canned ``gh`` output, collecting what it reports."""

    tmp_path: Path
    prs: list[dict]
    settings: dict = field(default_factory=dict)
    reported: list[tuple[str, str, str, dict]] = field(default_factory=list)
    machine: FakeMachine = field(init=False)

    def __post_init__(self) -> None:
        self.machine = FakeMachine({("gh", "search", "prs"): (0, "[]")})
        self.show(self.prs)

    def show(self, prs: list[dict]) -> None:
        self.machine.answers[("gh", "pr", "list")] = (0, json.dumps(prs))

    async def poll(self) -> None:
        async def report(event: str, key: str, text: str, data: Mapping) -> None:
            self.reported.append((event, key, text, dict(data)))

        await PrWatch().run(
            prakta_sdk.PluginContext(
                name="github_prs",
                settings={"repos": ["acme/widgets"], **self.settings},
                data_dir=str(self.tmp_path),
                machine=self.machine,
                reporter=report,
            )
        )


async def test_the_watch_reports_only_what_changed(tmp_path: Path) -> None:
    watched = Watched(tmp_path, [watch_pr()])
    await watched.poll()
    assert watched.reported == []

    watched.show([watch_pr("FAILURE", updated="2")])
    await watched.poll()
    await watched.poll()

    ((event, key, text, data),) = watched.reported
    assert event == "checks_failed"
    assert key.startswith("acme/widgets#7:checks:") and key.endswith(":2")
    assert "CI / test" in text
    assert data == {
        "repo": "acme/widgets",
        "pr": "https://github.com/acme/widgets/pull/7",
        "title": "Fix watch",
        "branch": "fix-watch",
    }
    assert load_state(tmp_path / STATE_FILE)["prs"]["acme/widgets#7"]["checks"] == "failed"
    argv = watched.machine.calls[0][0]
    assert argv[:6] == ["gh", "pr", "list", "--repo", "acme/widgets", "--state"]
    assert PR_LIST_FIELDS in argv


async def test_a_pr_that_left_the_list_is_reported_when_merged(tmp_path: Path) -> None:
    watched = Watched(tmp_path, [watch_pr()])
    await watched.poll()
    watched.show([])
    watched.machine.answers[("gh", "pr", "view")] = (0, '{"state": "MERGED"}')
    await watched.poll()
    await watched.poll()
    assert [(e, k) for e, k, _, _ in watched.reported] == [("merged", "acme/widgets#7")]


async def test_a_new_review_request_is_reported_but_not_the_ones_already_there(
    tmp_path: Path,
) -> None:
    watched = Watched(tmp_path, [])
    old = {"number": 1, "title": "Old", "url": "https://github.com/acme/widgets/pull/1"}
    new = {
        "number": 2,
        "title": "New",
        "url": "https://github.com/acme/widgets/pull/2",
        "repository": {"nameWithOwner": "acme/widgets"},
    }
    asked = ("gh", "search", "prs")
    watched.machine.answers[asked] = (0, json.dumps([old]))
    await watched.poll()
    watched.machine.answers[asked] = (0, json.dumps([old, new]))
    await watched.poll()
    await watched.poll()
    assert [(e, k) for e, k, _, _ in watched.reported] == [("review_requested", new["url"])]


async def test_the_watch_job_fails_when_gh_does(tmp_path: Path) -> None:
    watched = Watched(tmp_path, [])
    watched.machine.answers[("gh", "pr", "list")] = (1, "HTTP 502")
    with pytest.raises(RuntimeError, match="acme/widgets: gh pr list exited 1"):
        await watched.poll()


async def test_the_watch_reads_comments_only_when_enabled_and_active(tmp_path: Path) -> None:
    view = ("gh", "pr", "view", "https://github.com/acme/widgets/pull/7")
    details = {"comments": [{"id": "c1", "body": "baseline"}], "reviews": []}
    watched = Watched(tmp_path, [watch_pr()], settings={"include_comments": True})
    watched.machine.answers[view] = (0, json.dumps(details))

    def reads() -> int:
        return sum(call[0][1:3] == ["pr", "view"] for call in watched.machine.calls)

    await watched.poll()
    await watched.poll()
    assert reads() == 1 and watched.reported == []

    watched.show([watch_pr(updated="2")])
    details["comments"].append({"id": "c2", "author": {"login": "eve"}, "body": "new evidence"})
    watched.machine.answers[view] = (0, json.dumps(details))
    await watched.poll()
    ((event, _, text, _),) = watched.reported
    assert event == "comment" and "new evidence" in text


def acting(machine: FakeMachine, **settings: object) -> prakta_sdk.PluginContext:
    return prakta_sdk.PluginContext(name="github_prs", settings=dict(settings), machine=machine)


async def test_merging_uses_the_chosen_method() -> None:
    machine = FakeMachine({("gh", "pr", "merge"): (0, "")})
    done = await merge(acting(machine, merge_method="squash"), {"pr": "acme/widgets#7"})
    assert done == "已合并 acme/widgets#7"
    assert machine.calls[0][0] == ["gh", "pr", "merge", "7", "--repo", "acme/widgets", "--squash"]
    with pytest.raises(ValueError, match="不是 PR 的网址"):
        await merge(acting(machine), {"pr": "seven"})


async def test_rerunning_starts_only_failed_runs() -> None:
    machine = FakeMachine(
        {
            ("gh", "pr", "view"): (0, fixture("view_branch_fix-502.json")),
            ("gh", "run", "rerun"): (0, ""),
        }
    )
    url = "https://github.com/acme/relaydesk/pull/41"
    assert await rerun(acting(machine), {"pr": url}) == "已重跑 acme/relaydesk#41 未通过的检查"
    assert machine.calls[1][0] == [
        "gh", "run", "rerun", "1", "--failed", "--repo", "acme/relaydesk",
    ]  # fmt: skip

    machine.answers[("gh", "pr", "view")] = (0, fixture("view_checks_41.json"))
    assert "没有可以重跑的检查" in await rerun(acting(machine), {"pr": url})


async def test_commenting_hands_the_text_to_gh_as_one_argument() -> None:
    machine = FakeMachine({("gh", "pr", "comment"): (0, "")})
    await comment(acting(machine), {"pr": "acme/widgets#7", "text": "看过了；--help"})
    assert machine.calls[0][0][-2:] == ["--body", "看过了；--help"]


def test_entry_point_and_manifest() -> None:
    (job,) = entry_points(group=prakta_sdk.ENTRY_JOBS, name="pr_watch")
    assert job.load() is PrWatch
    assert (PrWatch.name, PrWatch.default_schedule) == ("pr_watch", "*/2 * * * *")
    manifest = json.loads(MANIFEST.read_text())
    assert manifest["name"] == "github_prs"
    assert manifest["version"] == version("prakta-plugin-github-prs")
    assert manifest["api"] == prakta_sdk.API
    assert {a["name"]: a.get("ask", False) for a in manifest["actions"]} == {
        "merge": True,
        "rerun": False,
        "comment": False,
    }


@pytest.mark.parametrize(
    ("code", "output", "ok", "text", "account"),
    [
        (0, "octocat", True, "使用这台机器上 gh 的登录", "octocat"),
        (
            4,
            "To get started with GitHub CLI, please run:  gh auth login",
            False,
            "gh auth login",
            "",
        ),
        (127, "", False, "没有找到 gh 命令", ""),
        (1, "gh: Bad credentials (HTTP 401)", False, "登录已失效", ""),
        (1, "error connecting to api.github.com", False, "gh auth status", ""),
    ],
)
async def test_check_says_who_gh_is_signed_in_as(
    code: int, output: str, ok: bool, text: str, account: str
) -> None:
    machine = FakeMachine({("gh", "api", "user"): (code, output)})
    result = await check(prakta_sdk.PluginContext(name="github_prs", machine=machine))
    assert (result.ok, result.account) == (ok, account)
    assert text in result.text


async def test_check_without_the_main_machine() -> None:
    result = await check(prakta_sdk.PluginContext(name="github_prs"))
    assert result == prakta_sdk.Check(False, "主机器离线")
