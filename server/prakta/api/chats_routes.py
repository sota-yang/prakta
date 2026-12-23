"""A Bot's chats with other people: what needs the owner, and stepping in."""

from __future__ import annotations

from typing import TYPE_CHECKING

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .http import ApiError, body, created, no_content, ok, path, query, query_int, route, text

if TYPE_CHECKING:
    from .facade import Api


def routes(api: Api) -> list[Route]:
    chats = api.chats

    async def overview(request: Request) -> Response:
        agent_id = path(request, "agentId")
        await api.agents.get_agent(agent_id)
        return ok(await chats.overview(agent_id))

    async def people(request: Request) -> Response:
        agent_id = path(request, "agentId")
        await api.agents.get_agent(agent_id)
        return ok(
            await chats.people(
                agent_id,
                query=query(request, "q") or "",
                topic=query(request, "topic") or "",
                cursor=query(request, "cursor") or "",
                limit=query_int(request, "limit", 30, low=1, high=100),
            )
        )

    async def dismiss(request: Request) -> Response:
        missed_id = path(request, "missedId")
        if not missed_id.isdigit():
            raise KeyError(f"no missed answer {missed_id}")
        await chats.dismiss(int(missed_id))
        return no_content()

    async def say(request: Request) -> Response:
        data = await body(request)
        await chats.say(path(request, "sessionId"), text(data, "text", required=True) or "")
        return no_content()

    async def correct(request: Request) -> Response:
        data = await body(request)
        send = data.get("send", False)
        if not isinstance(send, bool):
            raise ApiError(422, "invalid", "send must be true or false")
        return created(
            await chats.correct(
                path(request, "sessionId"),
                text(data, "right", required=True) or "",
                question=text(data, "question") or "",
                wrong=text(data, "wrong") or "",
                send=send,
            )
        )

    return [
        route("/api/agents/{agentId}/chats", overview, "GET"),
        route("/api/agents/{agentId}/chats/people", people, "GET"),
        route("/api/missed-answers/{missedId}", dismiss, "DELETE"),
        route("/api/sessions/{sessionId}/posts", say, "POST"),
        route("/api/sessions/{sessionId}/corrections", correct, "POST"),
    ]
