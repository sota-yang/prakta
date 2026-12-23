import { http, HttpResponse, ws, type HttpHandler, type WebSocketHandler } from "msw";
import { AGENT_COLORS } from "../api/types";
import type {
  Agent,
  AgentCreate,
  AgentDetail,
  AgentUpdate,
  AgentThings,
  AppearanceSettings,
  AppearanceUpdate,
  AskAnswer,
  Binding,
  BindingCreate,
  Branch,
  GeneralSettings,
  LiveClientMessage,
  Machine,
  ModelsConfig,
  Project,
  ProjectCreate,
  PullRequest,
  RepoCandidate,
  Schedule,
  ScheduleCreate,
  ScheduleUpdate,
  SessionCreate,
  Task,
  TaskCreate,
  SessionEntry,
  SessionTarget,
  SessionUpdate,
  TreeProjectBranch,
  UnboundChat,
  WorkerUpdate,
} from "../api/types";
import type { components } from "../api/schema.gen";
import { MockDb } from "./db";
import { clone, example, exampleKeys } from "./examples";
import { MockPlugins } from "./plugins";
import { Story } from "./story";

// MSW handlers that serve schemas/examples as the whole API, plus the
// `/api/live` socket and the scripted stories behind the write operations.

/** GET routes served straight from examples: path pattern -> operationId. */
const STATIC_GETS: Array<[string, string]> = [
  ["/api/health", "getHealth"],
  ["/api/agents/:agentId/files", "listAgentFiles"],
  ["/api/agents/:agentId/files/:fileId", "getAgentFile"],
  ["/api/agents/:agentId/files/:fileId/history", "listAgentFileHistory"],
  ["/api/owner/profile", "getOwnerProfile"],
  ["/api/machines/:machineId", "getMachine"],
  ["/api/projects", "listProjects"],
  ["/api/projects/:projectId", "getProject"],
  ["/api/projects/:projectId/branches", "listBranches"],
  ["/api/projects/:projectId/branches/:branchName/diff", "getBranchDiff"],
  ["/api/projects/:projectId/branches/:branchName/files", "listBranchFiles"],
  ["/api/projects/:projectId/branches/:branchName/files/:path", "getBranchFile"],
  ["/api/sessions/:sessionId/worker-events", "listSessionWorkerEvents"],
  ["/api/sessions/:sessionId/files/:path", "getSessionFile"],
  ["/api/sessions/:sessionId/preview", "getSessionPreview"],
  ["/api/things", "listThings"],
  ["/api/things/:thingId", "getThing"],
  ["/api/things/:thingId/trace", "getThingTrace"],
  ["/api/channels", "listChannels"],
  ["/api/people", "listPeople"],
  ["/api/skills", "listSkills"],
  ["/api/skills/:skillId", "getSkill"],
  ["/api/skills/:skillId/files/:path", "getSkillFile"],
  ["/api/market/entries/:entryId", "getMarketEntry"],
  ["/api/settings/about", "getAbout"],
  ["/api/usage", "getUsage"],
];

const notFound = () =>
  HttpResponse.json({ error: { code: "not_found", message: "no such example" } }, { status: 404 });

const invalid = (message: string) => HttpResponse.json({ error: { code: "invalid", message } }, { status: 422 });

/** The server's readable `when` texts (schedules `cron.from_description`); null for one it would refuse. */
function scheduleWhen(body: { when?: string; cron?: string }): string | null {
  if (body.cron) return body.cron.trim().split(/\s+/).length === 5 ? body.cron.trim() : null;
  const text = (body.when ?? "").trim();
  return /^(每天|工作日|每周[日一二三四五六天])\s*([01]?\d|2[0-3]):[0-5]\d([、,]\s*([01]?\d|2[0-3]):[0-5]\d)*$/.test(text) ? text : null;
}

const unauthorized = () =>
  HttpResponse.json({ error: { code: "unauthorized", message: "log in first" } }, { status: 401 });

export interface MockOptions {
  /** Start signed out so the login screen shows (`?login=1`). */
  signedOut?: boolean;
  tickMs?: number;
}

export interface MockWorld {
  db: MockDb;
  story: Story;
  handlers: Array<HttpHandler | WebSocketHandler>;
}

export function createMockWorld(opts: MockOptions = {}): MockWorld {
  const db = new MockDb();
  const story = new Story(db, opts.tickMs ?? 2400);
  let signedIn = !opts.signedOut;
  const bindings = clone(example<{ items: Binding[] }>("listBindings")?.items ?? []);
  let unbound = clone(example<{ items: UnboundChat[] }>("listUnboundChats")?.items ?? []);
  const general = example<GeneralSettings>("getGeneralSettings")!;
  const appearance = example<AppearanceSettings>("getAppearanceSettings")!;
  const models = example<ModelsConfig>("getModels")!;
  const machines = example<{ items: Machine[] }>("listMachines")!.items;
  const plugins = new MockPlugins(db);

  /** SOUL.md bodies of the Bots created in this world (the demo ones come from examples). */
  const personas = new Map<string, string>();
  /** A Bot's profile: its example when the demo world has one, with the live header fields over it. */
  const agentDetail = (id: string): AgentDetail | undefined => {
    const agent = db.agents.find((a) => a.id === id);
    if (!agent) return undefined;
    const base = example<AgentDetail>("getAgent", id);
    if (base) return { ...base, ...agent };
    const home = `agents/${id}`;
    return {
      ...agent,
      soul: { id: "agent", path: `${home}/SOUL.md`, kind: "soul", body_md: personas.get(id) ?? "" },
      memory: { total_count: 0 },
    } as AgentDetail;
  };
  /** Stands in for the server's model: a project named in the text, or words about code, mean coding. */
  const pickTarget = (text: string): SessionTarget => {
    const lower = text.toLowerCase();
    const known = allProjects();
    const named = known.find((p) => lower.includes(p.id.toLowerCase()));
    const coding = !!named || /代码|修|bug|测试|分支|重构|报错|[a-z_]+\.(py|ts|tsx|js|css|go|rs)\b/i.test(text);
    const agent = db.agents.find((a) => a.is_owner_assistant) ?? db.agents[0]!;
    return coding
      ? { kind: "worker", id: general.default_coder ?? db.workers[0]!.id, project_id: (named ?? known[0])?.id ?? null, reason: "要改代码", picked: true }
      : { kind: "agent", id: agent.id, project_id: null, reason: "日常的事", picked: true };
  };
  const guard = <T>(fn: () => T) => (signedIn ? fn() : unauthorized());
  const allProjects = () => [...db.tree.projects.map((p) => p.project), ...(db.tree.quiet_projects ?? [])];
  const json = (data: unknown) => (data === undefined ? notFound() : HttpResponse.json(data as object));
  const keyOf = (params: Record<string, string | readonly string[] | undefined>) =>
    Object.entries(params)
      // MSW/node adds a numeric `0` key with the request origin; ignore it.
      .filter(([k]) => !/^\d+$/.test(k))
      .map(([, v]) => decodeURIComponent(String(v)))
      .join("-");

  // Workspace facts the examples do not carry, per `<project>/<branch>`:
  // uncommitted files, commits ahead of the base and the open pull request.
  const facts = new Map<string, { dirty: number; ahead: number; pr: PullRequest | null }>();
  const branchOf = (params: Record<string, string | readonly string[] | undefined>) => {
    const projectId = String(params.projectId);
    const name = decodeURIComponent(String(params.branchName));
    const tb = db.tree.projects.find((p) => p.project.id === projectId)?.branches.find((b) => b.name === name);
    return { projectId, name, tb };
  };
  const factsOf = (projectId: string, name: string, tb: TreeProjectBranch) => {
    const key = `${projectId}/${name}`;
    let f = facts.get(key);
    if (!f) {
      f = { dirty: name === "quota-reset-hint" ? 2 : 0, ahead: tb.changes ? 1 : 0, pr: null };
      facts.set(key, f);
    }
    return f;
  };
  const liveOn = (projectId: string, name: string) =>
    [...db.sessions.values()].find(
      (s) => s.place.project_id === projectId && s.place.branch === name && (s.status === "running" || s.status === "waiting"),
    );
  const conflict = (code: string, message: string) =>
    HttpResponse.json({ error: { code, message } }, { status: 409 });
  const busy = (live: { id: string; title: string; status: string }, name: string) =>
    HttpResponse.json(
      {
        error: {
          code: "busy",
          message: `${live.title} 还在 ${name} 上干活，等它做完再删除、合并或提交`,
          details: [{ session_id: live.id, state: live.status }],
        },
      },
      { status: 409 },
    );

  const handlers: Array<HttpHandler | WebSocketHandler> = [
    http.get("*/api/auth/session", () =>
      signedIn ? json(example("getAuthSession")) : HttpResponse.json({ authenticated: false, owner: null }, { status: 401 }),
    ),
    http.post("*/api/auth/login", async ({ request }) => {
      const body = (await request.json()) as { token?: string };
      if (!body.token) return unauthorized();
      signedIn = true;
      return json(example("getAuthSession"));
    }),
    http.post("*/api/auth/logout", () => {
      signedIn = false;
      return new HttpResponse(null, { status: 204 });
    }),
    http.get("*/api/tree", () => guard(() => json(db.tree))),
    http.get("*/api/search", ({ request }) =>
      guard(() => {
        // Examples per query are named getSearch__q-<query>; other queries find nothing.
        const q = new URL(request.url).searchParams.get("q") ?? "";
        if (!q) return json(example("getSearch"));
        const hit = exampleKeys("getSearch").includes(`q-${q}`) ? example("getSearch", `q-${q}`) : undefined;
        return json(hit ?? { query: q, groups: [] });
      }),
    ),
    http.get("*/api/overview", () => guard(() => json(db.overview))),
    http.get("*/api/cards", () => guard(() => json(db.cards))),
    http.get("*/api/asks", ({ request }) =>
      guard(() => {
        const state = new URL(request.url).searchParams.get("state");
        const items = [...db.asks.values()].filter((a) => !state || a.state === state);
        return json({ items });
      }),
    ),
    http.get("*/api/asks/:askId", ({ params }) => guard(() => json(db.asks.get(String(params.askId))))),
    http.post("*/api/asks/:askId/answer", async ({ params, request }) => {
      if (!signedIn) return unauthorized();
      const body = (await request.json()) as AskAnswer;
      const result = story.answer(String(params.askId), body);
      if (!result) return notFound();
      return json({ ask: result.ask, sessions: result.sessions, entries: [] });
    }),
    http.get("*/api/agents", () => guard(() => json({ items: db.agents }))),
    http.post("*/api/agents", async ({ request }) => {
      if (!signedIn) return unauthorized();
      const body = (await request.json()) as AgentCreate;
      const id = body.id ?? `bot-${db.agents.length + 1}`;
      if (!/^[a-z0-9][a-z0-9_-]{0,63}$/.test(id)) return invalid(`an agent id is lowercase letters, digits, - and _: '${id}'`);
      if (!body.name?.trim()) return invalid("an agent needs a name");
      if (db.agents.some((a) => a.id === id)) {
        return HttpResponse.json({ error: { code: "conflict", message: `agent '${id}' already exists` } }, { status: 409 });
      }
      const used = new Set(db.agents.map((a) => a.color));
      const agent: Agent = {
        id,
        name: body.name.trim(),
        color: body.color || (AGENT_COLORS.find(([key]) => !used.has(key)) ?? AGENT_COLORS[0]!)[0],
        model: body.model || (example<{ default_model: string }>("getModels")?.default_model ?? ""),
        order: db.agents.length,
        is_owner_assistant: false,
        description: body.description || null,
        dm_session_id: `dm-${id}`,
        skills: [],
        open_asks: 0,
        busy: false,
      };
      db.addAgent(agent);
      personas.set(agent.id, body.persona ?? "");
      return HttpResponse.json(agentDetail(agent.id), { status: 201 });
    }),
    http.get("*/api/agents/:agentId", ({ params }) => guard(() => json(agentDetail(String(params.agentId))))),
    http.get("*/api/sessions/:sessionId/context", ({ params }) =>
      guard(() => {
        const s = db.sessions.get(String(params.sessionId));
        if (!s) return notFound();
        // The demo world measured its agents' last turns; workers and new Bots have none yet.
        const measured = s.kind === "conversation" && !personas.has(s.actor.id);
        return json(measured ? example("getSessionContext") : { model: null, input_tokens: null, context_window: null });
      }),
    ),
    http.get("*/api/agents/:agentId/things", ({ params }) =>
      guard(() => {
        const id = String(params.agentId);
        const base = example<AgentThings>("getAgentThings", id) ?? {};
        const schedules = [...db.schedules.values()].filter((s) => s.agent_id === id);
        const mine = (sid: string) => db.sessions.get(sid)?.actor.id === id;
        return json({
          ...base,
          asks: [...db.asks.values()].filter((a) => a.state === "open" && mine(a.session_id)),
          running: [...db.sessions.values()].filter((s) => s.status === "running" && s.actor.id === id),
          schedules,
        });
      }),
    ),
    http.get("*/api/sessions", () => guard(() => json({ items: [...db.sessions.values()] }))),
    http.post("*/api/sessions", async ({ request }) => {
      if (!signedIn) return unauthorized();
      const body = (await request.json()) as SessionCreate;
      return HttpResponse.json(story.create(body), { status: 201 });
    }),
    http.post("*/api/tasks", async ({ request }) => {
      if (!signedIn) return unauthorized();
      const { prompt, bot_id } = (await request.json()) as TaskCreate;
      const s = story.create({ kind: "conversation", agent_id: bot_id ?? "main", prompt, read_only: false });
      const now = new Date().toISOString();
      const task: Task = {
        id: s.id,
        title: s.title,
        goal: prompt,
        bot_id: bot_id ?? "main",
        state: "running",
        seen: true,
        pinned: false,
        archived: false,
        workers: [],
        outputs: [],
        created_at: now,
        updated_at: now,
      };
      return HttpResponse.json(task, { status: 201 });
    }),
    http.get("*/api/sessions/:sessionId", ({ params }) => guard(() => json(db.sessions.get(String(params.sessionId))))),
    http.post("*/api/sessions/target", async ({ request }) => {
      if (!signedIn) return unauthorized();
      const { text } = (await request.json()) as { text?: string };
      return text?.trim() ? json(pickTarget(text)) : invalid("text is required");
    }),
    http.patch("*/api/sessions/:sessionId", async ({ params, request }) => {
      if (!signedIn) return unauthorized();
      const s = db.sessions.get(String(params.sessionId));
      if (!s) return notFound();
      if (s.kind !== "worker") return invalid("only coding conversations pick their own model");
      const { model, effort } = (await request.json()) as SessionUpdate;
      const known = db.workers.find((w) => w.id === s.actor.id)?.models ?? [];
      if (model && !known.some((m) => m.id === model)) return invalid(`${s.actor.name} has no model ${model}`);
      return json(db.patchSession(s.id, { ...(model !== undefined ? { model } : {}), ...(effort !== undefined ? { effort } : {}) }));
    }),
    http.post("*/api/sessions/:sessionId/stop", ({ params }) =>
      guard(() => json(story.stopSession(String(params.sessionId)))),
    ),
    http.post("*/api/sessions/:sessionId/read", async ({ params, request }) => {
      if (!signedIn) return unauthorized();
      const body = (await request.json()) as { read?: unknown };
      if (typeof body.read !== "boolean") return invalid("read must be true or false");
      return json(db.markRead(String(params.sessionId), body.read));
    }),
    http.get("*/api/sessions/:sessionId/entries", ({ params, request }) =>
      guard(() => {
        const list = db.entries.get(String(params.sessionId));
        return list ? json(entryPage(list, new URL(request.url).searchParams)) : notFound();
      }),
    ),
    http.get("*/api/sessions/:sessionId/entries/:seq/tools/:index", ({ params }) =>
      guard(() => {
        const entry = db.entries.get(String(params.sessionId))?.find((e) => e.seq === Number(params.seq));
        const step = entry?.tools?.[Number(params.index)];
        return step ? json({ ...step, cut: false }) : notFound();
      }),
    ),
    http.post("*/api/sessions/:sessionId/messages", async ({ params, request }) => {
      if (!signedIn) return unauthorized();
      const body = (await request.json()) as { text: string };
      const entry = story.message(String(params.sessionId), body.text);
      return entry ? HttpResponse.json({ entry }, { status: 201 }) : notFound();
    }),
    http.get("*/api/sessions/:sessionId/trace", ({ params }) => guard(() => json(db.trace(String(params.sessionId))))),
    http.get("*/api/sessions/:sessionId/panels", ({ params }) =>
      guard(() => {
        const s = db.sessions.get(String(params.sessionId));
        if (!s) return notFound();
        // The demo world's plugins bring branch panels only.
        const onBranch = s.kind === "worker" && !!s.place.branch;
        return json(onBranch ? example("listSessionPanels") : { items: [] });
      }),
    ),
    http.get("*/api/sessions/:sessionId/panels/:panelId", ({ params }) =>
      guard(() => json(db.panel(String(params.sessionId), String(params.panelId)))),
    ),
    http.get("*/api/sessions/:sessionId/diff", ({ params }) =>
      guard(() => {
        const id = String(params.sessionId);
        const s = db.sessions.get(id);
        const own = example("getSessionDiff", id);
        if (own && (id === "w502" || id === "r502" || ["tterm", "wnoeta", "wrewrite"].includes(id))) return json(own);
        return json({ base: "main", head: s?.place.branch ?? "", added: 0, removed: 0, files: [] });
      }),
    ),
    http.get("*/api/agents/:agentId/files/:fileId", ({ params }) =>
      guard(() => json(agentFileExample(String(params.agentId), String(params.fileId)))),
    ),
    http.get("*/api/skills/:skillId/files/:path", ({ params }) =>
      guard(() => {
        const skillId = String(params.skillId);
        const path = decodeURIComponent(String(params.path));
        const key = skillFileKey(skillId, path);
        const hit = example("getSkillFile", key);
        if (hit) return json(hit);
        const base = example("getSkillFile") ?? { path, content: "", editable: true };
        return json({ ...base, path });
      }),
    ),
    http.get("*/api/agents/:agentId/files/:fileId/history", () =>
      guard(() => json(example("listAgentFileHistory"))),
    ),
    http.get("*/api/schedules", () => guard(() => json({ items: [...db.schedules.values()] }))),
    http.post("*/api/schedules", async ({ request }) => {
      if (!signedIn) return unauthorized();
      const body = (await request.json()) as ScheduleCreate;
      const when = scheduleWhen(body);
      if (when === null) return invalid("给一个能读懂的时间：每天 09:00、工作日 09:30、每周三 11:00，或 cron 表达式");
      const agent = db.agents.find((a) => a.id === body.agent_id);
      const id = `sch-${db.schedules.size + 1}-${Date.now().toString(36)}`;
      const s: Schedule = {
        id,
        title: body.title,
        when,
        cron: body.cron ?? null,
        timezone: "Asia/Shanghai",
        agent_id: body.agent_id,
        agent: agent ? { kind: "agent", id: agent.id, name: agent.name, color: agent.color, icon: agent.icon } : null,
        kind: "message",
        message: body.message ?? "",
        plugin_id: null,
        job: null,
        enabled: body.enabled ?? true,
        session_ids: [],
        last_run_at: null,
        next_run_at: null,
      };
      db.schedules.set(id, s);
      return HttpResponse.json(s, { status: 201 });
    }),
    http.patch("*/api/schedules/:scheduleId", async ({ params, request }) => {
      if (!signedIn) return unauthorized();
      const s = db.schedules.get(String(params.scheduleId));
      if (!s) return notFound();
      const body = (await request.json()) as ScheduleUpdate;
      const when = body.when !== undefined || body.cron !== undefined ? scheduleWhen(body) : s.when;
      if (when === null) return invalid("给一个能读懂的时间：每天 09:00、工作日 09:30、每周三 11:00，或 cron 表达式");
      const next: Schedule = {
        ...s,
        ...(body.title !== undefined ? { title: body.title } : {}),
        ...(body.message !== undefined ? { message: body.message } : {}),
        ...(body.enabled !== undefined ? { enabled: body.enabled } : {}),
        ...(body.cron !== undefined ? { cron: body.cron } : {}),
        when,
      };
      db.schedules.set(s.id, next);
      return json(next);
    }),
    http.delete("*/api/schedules/:scheduleId", ({ params }) => {
      if (!signedIn) return unauthorized();
      return db.schedules.delete(String(params.scheduleId)) ? new HttpResponse(null, { status: 204 }) : notFound();
    }),
    http.put("*/api/projects/:projectId/branches/:branchName/files/:path", async ({ params, request }) => {
      if (!signedIn) return unauthorized();
      const { content = "" } = (await request.json()) as { content?: string };
      const path = decodeURIComponent(String(params.path));
      const lines = content.split("\n").map((text, i) => ({ n: i + 1, text, changed: false }));
      return json({ path, content, language: null, lines, changed_lines: [] });
    }),
    http.put("*/api/agents/:agentId/files/:fileId", async ({ params, request }) => {
      if (!signedIn) return unauthorized();
      const { content } = (await request.json()) as { content?: string };
      const agentId = String(params.agentId);
      const fileId = String(params.fileId);
      // Mirrors Decision 9 / server soul.parse: a SOUL.md must carry frontmatter.
      if (fileId === "agent" && !isValidSoul(content ?? "")) {
        return HttpResponse.json(
          { error: { code: "invalid_agent_file", message: "SOUL.md 解析失败：缺少 frontmatter 或 name 不合法" } },
          { status: 422 },
        );
      }
      const current = (agentFileExample(agentId, fileId) ?? {}) as Record<string, unknown>;
      const front = /^---[ \t]*\r?\n([\s\S]*?)\r?\n---[ \t]*\r?\n?/.exec(content ?? "");
      if (!front) return json({ ...current, content, body_md: content ?? (current.body_md as string | undefined) });
      return json({ ...current, content, frontmatter_raw: front[1], body_md: (content ?? "").slice(front[0].length).replace(/^\n/, "") });
    }),
    http.get("*/api/agents/:agentId/files/:fileId/history/:commitId", ({ params }) =>
      guard(() => {
        const commit = example<{ id: string }>("getAgentFileCommit");
        const listed = example<{ items: Array<{ id: string }> }>("listAgentFileHistory")?.items.find((c) => c.id === params.commitId);
        if (!listed) return notFound();
        return json(commit && commit.id === listed.id ? commit : { ...listed, diff: "" });
      }),
    ),
    http.post("*/api/agents/:agentId/files/:fileId/history/:commitId/revert", ({ params }) => {
      if (!signedIn) return unauthorized();
      const current = (agentFileExample(String(params.agentId), String(params.fileId)) ?? {}) as Record<string, unknown>;
      return json({ ...current, reverted_to: String(params.commitId) });
    }),
    http.patch("*/api/agents/:agentId", async ({ params, request }) => {
      if (!signedIn) return unauthorized();
      const id = String(params.agentId);
      const body = (await request.json()) as AgentUpdate;
      if (body.color && !AGENT_COLORS.some(([key]) => key === body.color)) return invalid(`unknown colour ${body.color}`);
      const { model, effort, ...rest } = body;
      const picked = { ...(model ? { model } : {}), ...(effort ? { effort } : {}) };
      if (!db.updateAgent(id, { ...rest, ...picked })) return notFound();
      return json(agentDetail(id));
    }),
    http.get("*/api/settings/general", () => guard(() => json(general))),
    http.put("*/api/settings/general", async ({ request }) => {
      if (!signedIn) return unauthorized();
      const { quick_tiers: tiers, ...rest } = (await request.json()) as components["schemas"]["GeneralSettingsUpdate"];
      Object.assign(general, rest);
      const defaults = example<GeneralSettings>("getGeneralSettings")!.quick_tiers ?? [];
      general.quick_tiers = (general.quick_tiers ?? []).map((t) => {
        const choice = tiers?.[t.tier];
        if (choice === undefined) return t;
        return choice ? { ...t, ...choice, custom: true } : defaults.find((d) => d.tier === t.tier)!;
      });
      return json(general);
    }),
    http.get("*/api/settings/appearance", () => guard(() => json(appearance))),
    http.put("*/api/settings/appearance", async ({ request }) => {
      if (!signedIn) return unauthorized();
      return json(Object.assign(appearance, (await request.json()) as AppearanceUpdate));
    }),
    http.get("*/api/models", () => guard(() => json(models))),
    http.put("*/api/models/default", async ({ request }) => {
      if (!signedIn) return unauthorized();
      models.default_model = ((await request.json()) as { model: string }).model;
      return json({ ok: true, default_model: models.default_model });
    }),
    http.put("*/api/skills/:skillId/files/:path", async ({ params, request }) => {
      if (!signedIn) return unauthorized();
      const skill = example<{ read_only?: boolean }>("getSkill", String(params.skillId));
      if (skill?.read_only) return HttpResponse.json({ error: { code: "read_only", message: "插件技能只读" } }, { status: 409 });
      const body = (await request.json()) as { content?: string };
      const skillFile = (example("getSkillFile", skillFileKey(String(params.skillId), String(params.path))) ?? {}) as Record<string, unknown>;
      return json({ ...skillFile, content: body.content ?? "" });
    }),
    http.get("*/api/plugins", () => guard(() => json({ items: plugins.list() }))),
    http.get("*/api/plugins/:pluginId", ({ params }) => guard(() => json(plugins.detail(String(params.pluginId))))),
    http.get("*/api/plugins/:pluginId/settings", ({ params }) => guard(() => json(plugins.settings(String(params.pluginId))))),
    http.put("*/api/plugins/:pluginId/settings", async ({ params, request }) => {
      if (!signedIn) return unauthorized();
      return json(plugins.saveSettings(String(params.pluginId), (await request.json()) as Record<string, unknown>));
    }),
    http.post("*/api/plugins/:pluginId/enable", ({ params }) =>
      guard(() => json(plugins.change(String(params.pluginId), { enabled: true }))),
    ),
    http.post("*/api/plugins/:pluginId/disable", ({ params }) =>
      guard(() => json(plugins.change(String(params.pluginId), { enabled: false }))),
    ),
    http.post("*/api/plugins/:pluginId/update", ({ params }) => guard(() => json(plugins.update(String(params.pluginId))))),
    http.delete("*/api/plugins/:pluginId", ({ params }) =>
      guard(() => (plugins.uninstall(String(params.pluginId)) ? new HttpResponse(null, { status: 204 }) : notFound())),
    ),
    http.post("*/api/plugins/:pluginId/check-update", ({ params }) =>
      guard(() => {
        const p = plugins.detail(String(params.pluginId));
        return p ? json({ current_version: p.version ?? "", update: p.update ?? null }) : notFound();
      }),
    ),
    http.get("*/api/workers", () => guard(() => json({ items: db.workers }))),
    http.patch("*/api/workers/:workerId", async ({ params, request }) => {
      if (!signedIn) return unauthorized();
      const i = db.workers.findIndex((w) => w.id === String(params.workerId));
      if (i < 0) return notFound();
      db.workers[i] = { ...db.workers[i]!, ...((await request.json()) as WorkerUpdate) };
      return json(db.workers[i]);
    }),
    http.get("*/api/market/entries", () => guard(() => json({ items: plugins.market }))),
    http.post("*/api/market/entries/:entryId/install", ({ params }) =>
      guard(() => {
        const result = plugins.install(String(params.entryId));
        return result ? HttpResponse.json(result, { status: 201 }) : notFound();
      }),
    ),
    http.get("*/api/market/sources", () => guard(() => json({ items: plugins.sources }))),
    http.post("*/api/market/sources", async ({ request }) => {
      if (!signedIn) return unauthorized();
      const { repo } = (await request.json()) as { repo: string };
      plugins.sources.push({ id: repo, repo });
      return HttpResponse.json({ id: repo, repo }, { status: 201 });
    }),
    http.post("*/api/machines/:machineId/workers/:workerId/:action", ({ params }) =>
      guard(() => json(plugins.installWorker(String(params.machineId), String(params.workerId)))),
    ),
    http.get("*/api/machines", () => guard(() => json({ items: machines }))),
    http.patch("*/api/machines/:machineId", async ({ params, request }) => {
      if (!signedIn) return unauthorized();
      const machine = machines.find((m) => m.id === String(params.machineId));
      return json(machine && Object.assign(machine, (await request.json()) as Partial<Machine>));
    }),
    http.post("*/api/machines", async ({ request }) => {
      if (!signedIn) return unauthorized();
      const body = (await request.json().catch(() => ({}))) as { name?: string };
      const join = (example("createMachine") ?? {}) as Record<string, unknown>;
      return HttpResponse.json({ ...join, name: body.name ?? (join.name as string) ?? "新机器" }, { status: 201 });
    }),
    http.get("*/api/projects/repo-scan", () =>
      guard(() => {
        const found = example<{ items: RepoCandidate[] }>("scanProjectRepos")?.items ?? [];
        const known = new Set(allProjects().map((p) => p.path));
        return json({ items: found.filter((c) => !known.has(c.path)) });
      }),
    ),
    http.post("*/api/projects", async ({ request }) => {
      if (!signedIn) return unauthorized();
      const body = (await request.json()) as ProjectCreate;
      const fail = (status: number, code: string, message: string) =>
        HttpResponse.json({ error: { code, message } }, { status });
      if (body.path && /not-a-repo/.test(body.path)) return fail(422, "invalid", `${body.path} is not a git repository`);
      const base = example<Project>("createProject")!;
      const root = "~/prakta-projects";
      const path = body.path ?? `${root}/${body.id}`;
      if (allProjects().some((p) => p.id === body.id || p.path === path)) {
        return fail(409, "conflict", `${path} already exists`);
      }
      const project: Project = { ...base, id: body.id, path, remote_url: body.remote_url ?? null, machine_id: body.machine_id ?? base.machine_id };
      db.addProject(project);
      return HttpResponse.json(project, { status: 201 });
    }),
    http.get("*/api/projects/:projectId/branches", ({ params }) =>
      guard(() => {
        const projectId = String(params.projectId);
        const listed = example<{ items: Branch[] }>("listBranches")?.items ?? [];
        const tp = db.tree.projects.find((p) => p.project.id === projectId);
        if (!tp) return notFound();
        return json({
          items: tp.branches.map(
            (b) => listed.find((x) => x.id === b.id) ?? { id: b.id, project_id: projectId, name: b.name, listed_as: b.listed_as },
          ),
        });
      }),
    ),
    http.get("*/api/projects/:projectId/branches/:branchName/status", ({ params }) =>
      guard(() => {
        const { projectId, name, tb } = branchOf(params);
        if (!tb) return notFound();
        const f = factsOf(projectId, name, tb);
        const live = liveOn(projectId, name);
        const base = !!tb.main_checkout;
        return json({
          id: tb.id,
          name,
          title: tb.title ?? null,
          main_checkout: base,
          path: base ? `~/code/${projectId}` : `~/.prakta/worktrees/${projectId}/${name}`,
          base: tb.base ?? "main",
          ahead: base ? null : f.ahead,
          behind: base ? null : 0,
          dirty_count: f.dirty,
          dirty_files: Array.from({ length: f.dirty }, (_, i) => `file-${i + 1}.py`),
          last_commit: { sha: "9f3c2a1d7e", subject: tb.title ?? name },
          busy: !base && !!live,
          busy_session_id: base ? null : (live?.id ?? null),
          github: !base,
          pr: f.pr,
        });
      }),
    ),
    http.patch("*/api/projects/:projectId/branches/:branchName", async ({ params, request }) => {
      if (!signedIn) return unauthorized();
      const { projectId, name, tb } = branchOf(params);
      if (!tb) return notFound();
      if (tb.main_checkout) return invalid("这是你机器上的本地目录，不能改名");
      const { title } = (await request.json()) as { title: string };
      db.renameBranch(projectId, name, title.trim());
      return json({ id: tb.id, project_id: projectId, name, title: title.trim() || null, listed_as: tb.listed_as });
    }),
    http.post("*/api/projects/:projectId/branches/:branchName/commit", async ({ params, request }) => {
      if (!signedIn) return unauthorized();
      const { projectId, name, tb } = branchOf(params);
      if (!tb) return notFound();
      const live = liveOn(projectId, name);
      if (live) return busy(live, name);
      const f = factsOf(projectId, name, tb);
      if (!f.dirty) return conflict("clean", `${name} 没有要提交的改动`);
      const { message } = (await request.json()) as { message: string };
      const files = f.dirty;
      f.dirty = 0;
      f.ahead += 1;
      return json({
        commit: "c0ffee1234",
        subject: message.split("\n")[0],
        files,
        branch: { id: tb.id, project_id: projectId, name, listed_as: tb.listed_as, ahead: f.ahead, dirty: false },
      });
    }),
    http.post("*/api/projects/:projectId/branches/:branchName/pr", ({ params }) =>
      guard(() => {
        const { projectId, name, tb } = branchOf(params);
        if (!tb) return notFound();
        if (tb.main_checkout) return invalid("这是你机器上的本地目录，不能开 PR");
        const f = factsOf(projectId, name, tb);
        if (f.dirty) return conflict("dirty", `分支 ${name} 里有没提交的改动，先提交再开 PR`);
        if (!f.ahead) return conflict("clean", `${name} 相对 ${tb.base ?? "main"} 还没有提交`);
        f.pr ??= {
          number: 7,
          url: `https://github.com/acme/${projectId}/pull/7`,
          state: "open",
          title: tb.title ?? name,
          checks: "running",
          checks_total: 1,
          checks_failed: 0,
        };
        return json(f.pr);
      }),
    ),
    http.delete("*/api/projects/:projectId/branches/:branchName", ({ params }) =>
      guard(() => {
        const { projectId, name, tb } = branchOf(params);
        if (!tb) return notFound();
        const live = liveOn(projectId, name);
        if (live) return busy(live, name);
        db.removeBranch(projectId, name);
        facts.delete(`${projectId}/${name}`);
        return new HttpResponse(null, { status: 204 });
      }),
    ),
    http.post("*/api/projects/:projectId/branches/:branchName/merge", ({ params }) =>
      guard(() => {
        const projectId = String(params.projectId);
        const name = decodeURIComponent(String(params.branchName));
        const tb = db.tree.projects.find((p) => p.project.id === projectId)?.branches.find((b) => b.name === name);
        if (!tb) return notFound();
        const live = liveOn(projectId, name);
        if (live) {
          return HttpResponse.json(
            {
              error: {
                code: "busy",
                message: `${live.title} 还在 ${name} 上干活，等它做完再合`,
                details: [{ session_id: live.id, state: live.status }],
              },
            },
            { status: 409 },
          );
        }
        const pr = facts.get(`${projectId}/${name}`)?.pr ?? null;
        db.removeBranch(projectId, name);
        facts.delete(`${projectId}/${name}`);
        return json({
          merged: true,
          commit: "9f3c2a1d7e",
          conflicts: [],
          via: pr ? "github" : "local",
          pr_number: pr?.number ?? null,
          branch: { id: tb.id, project_id: projectId, name, listed_as: tb.listed_as },
          deploy: null,
        });
      }),
    ),
    http.get("*/api/bindings", ({ request }) =>
      guard(() => {
        const agentId = new URL(request.url).searchParams.get("agent_id");
        return json({ items: agentId ? bindings.filter((b) => b.agent_id === agentId) : bindings });
      }),
    ),
    http.get("*/api/bindings/unbound", () => guard(() => json({ items: unbound }))),
    http.post("*/api/bindings", async ({ request }) => {
      if (!signedIn) return unauthorized();
      const body = (await request.json()) as BindingCreate;
      const created: Binding = {
        match_type: "group",
        wake_mode: null,
        ...body,
        id: `bind-${bindings.length + 1}`,
        session_ids: [],
        enabled: body.enabled ?? true,
      };
      bindings.push(created);
      unbound = unbound.filter((c) => !(c.channel === body.channel && c.chat_id === body.chat_id));
      return HttpResponse.json(created, { status: 201 });
    }),
    http.patch("*/api/bindings/:bindingId", async ({ request, params }) => {
      if (!signedIn) return unauthorized();
      const i = bindings.findIndex((b) => b.id === String(params.bindingId));
      if (i < 0) return notFound();
      bindings[i] = { ...bindings[i]!, ...((await request.json()) as Partial<Binding>) };
      return json(bindings[i]);
    }),
    ...STATIC_GETS.map(([path, op]) =>
      http.get(`*${path}`, ({ params }) => guard(() => json(example(op, Object.keys(params).length ? keyOf(params) : undefined)))),
    ),
    liveHandler(db),
  ];

  return { db, story, handlers };
}

/** One page of an ascending timeline, cut the way the server's `entry_page` cuts it. */
function entryPage(entries: SessionEntry[], q: URLSearchParams) {
  const num = (k: string) => (q.get(k) == null ? null : Number(q.get(k)));
  const after = num("after") ?? num("cursor");
  const before = num("before");
  const limit = Math.min(200, Math.max(1, num("limit") ?? 100));
  let page: SessionEntry[];
  let moreAfter = false;
  if (after != null) {
    const rest = entries.filter((e) => e.seq > after);
    page = rest.slice(0, limit);
    moreAfter = rest.length > page.length;
  } else if (before != null) {
    page = entries.filter((e) => e.seq < before).slice(-limit);
    moreAfter = page.length > 0 && entries[entries.length - 1]!.seq > page[page.length - 1]!.seq;
  } else {
    page = entries.slice(-limit);
  }
  const moreBefore = page.length > 0 && entries[0]!.seq < page[0]!.seq;
  return {
    items: page,
    next_cursor: moreAfter ? String(page[page.length - 1]!.seq) : null,
    prev_cursor: moreBefore ? String(page[0]!.seq) : null,
  };
}

/**
 * The examples file naming only carries variants for the demo agent (`cs`):
 * `getAgentFile__cs-index`, `__cs-m0`, `__owner`. Other agents and slash
 * paths fall back to the generic SOUL example, like the contract examples do.
 */
function agentFileExample(agentId: string, fileId: string) {
  if (fileId === "owner") return example("getAgentFile", "owner");
  if (fileId === "index") return example("getAgentFile", agentId === "cs" ? "cs-index" : undefined);
  if (/^m\d+$/.test(fileId)) return example("getAgentFile", agentId === "cs" ? `cs-${fileId}` : undefined);
  if (agentId === "cs" && fileId === "agent") return example("getAgentFile");
  // A slash-separated path under the agent dir: the generator's generic
  // "other" shape (empty body) would lose the demo SOUL; serve the SOUL for
  // the SOUL file and an empty-but-ok file for everything else.
  if (fileId.endsWith("SOUL.md")) return example("getAgentFile");
  return example("getAgentFile") ?? { id: fileId, path: fileId, kind: "other", body_md: "", content: "", read_only: false };
}

/** Minimal SOUL frontmatter check mirroring server `soul.parse` failures. */
function isValidSoul(content: string): boolean {
  const m = /^---[ \t]*\r?\n([\s\S]*?)\r?\n---/.exec(content);
  if (!m) return false;
  return /^name:\s*\S/m.test(m[1]!) && !/^name:\s*\S*:\S*/m.test(m[1]!);
}

/** Example variant key for a skill file path (only two are canned). */
function skillFileKey(skillId: string, path: string): string | undefined {
  if (skillId === "cso" && path === "scripts/usage.py") return "cso-usage";
  if (skillId === "lark-im" && path === "SKILL.md") return "lark-im";
  return undefined;
}

/** `/api/live`: topic subscriptions, snapshots on subscribe, fan-out of mock changes. */
function liveHandler(db: MockDb): WebSocketHandler {
  const live = ws.link(/\/api\/live$/);
  return live.addEventListener("connection", ({ client }) => {
    const topics = new Set<string>();
    const send = (msg: unknown) => client.send(JSON.stringify(msg));
    const off = db.on((topic, op, data) => {
      if (topics.has(topic)) send({ topic, op, data });
    });
    // A pretend shell: it echoes what is typed and answers each line, so the
    // terminal tab works in mock mode; the real one is a PTY on a machine.
    const lines = new Map<string, string>();
    // `branch:<project>/<branch>` opens the branch workspace's shell directly;
    // anything else names a worker session (the server's `_branch_terminal`).
    const branchOf = (topic: string): string | undefined => {
      const id = topic.slice("terminal:".length);
      if (id.startsWith("branch:")) return id.slice("branch:".length).split("/").slice(1).join("/") || undefined;
      const s = db.sessions.get(id);
      return s && s.kind === "worker" ? (s.place.branch ?? undefined) : undefined;
    };
    const openTerminal = (topic: string) => {
      const branch = branchOf(topic);
      if (!branch) {
        send({ op: "exit", topic, code: -1, reason: `session ${topic.slice(9)} does not work on a branch` });
        return;
      }
      lines.set(topic, "");
      send({ op: "open", topic, cols: 120, rows: 30 });
      send({ op: "output", topic, data: `${branch} $ ` });
    };
    const typeInto = (topic: string, data: string) => {
      if (!topics.has(topic) || !lines.has(topic)) return;
      const branch = branchOf(topic) ?? "";
      for (const ch of data) {
        if (ch === "\r") {
          const line = lines.get(topic) ?? "";
          lines.set(topic, "");
          const answer = line.trim() ? `\r\nmock: ${line.trim()}` : "";
          send({ op: "output", topic, data: `${answer}\r\n${branch} $ ` });
        } else if (ch === "\u007f") {
          const line = lines.get(topic) ?? "";
          if (line) send({ op: "output", topic, data: "\b \b" });
          lines.set(topic, line.slice(0, -1));
        } else {
          lines.set(topic, (lines.get(topic) ?? "") + ch);
          send({ op: "output", topic, data: ch });
        }
      }
    };
    client.addEventListener("message", (event) => {
      let msg: LiveClientMessage;
      try {
        msg = JSON.parse(String(event.data)) as LiveClientMessage;
      } catch {
        return;
      }
      if (msg.op === "ping") send({ op: "pong" });
      else if (msg.op === "subscribe") {
        for (const t of msg.topics) {
          if (topics.has(t)) continue;
          topics.add(t);
          if (t.startsWith("terminal:")) {
            openTerminal(t);
            continue;
          }
          const snap = db.snapshotFor(t);
          if (snap !== undefined) send({ topic: t, op: "snapshot", data: snap });
        }
      } else if (msg.op === "unsubscribe") {
        for (const t of msg.topics) {
          topics.delete(t);
          lines.delete(t);
        }
      } else if (msg.op === "input") {
        typeInto(msg.topic, msg.data);
      }
    });
    client.addEventListener("close", () => {
      off();
    });
  });
}
