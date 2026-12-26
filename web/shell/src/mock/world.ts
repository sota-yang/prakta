import { http, HttpResponse, ws, type HttpHandler, type WebSocketHandler } from "msw";
import type {
  ActionMode,
  Agent,
  AgentDetail,
  AgentPlugin,
  Ask,
  AskAnswer,
  LiveClientMessage,
  LiveDataFrame,
  MemoryList,
  ModelsConfig,
  Output,
  OutputComment,
  OutputDetail,
  Overview,
  Plugin,
  PluginAccount,
  PluginCheck,
  PluginDetail,
  PluginSettings,
  Session,
  SessionEntry,
  Setup,
  SetupChange,
  SetupKind,
  Skill,
  Task,
  TaskCreate,
  TaskStopped,
  Tree,
  Usage,
} from "../api/types";
import { isFollowed } from "../api/liveCache";
import recording from "./world.json?raw";

type Row = Record<string, unknown>;
type Items<T> = { items: T[] };

interface Recording {
  /** The moment the recorded world's timeline ends at. */
  now: string;
  /** Path -> what the server answered. */
  answers: Record<string, unknown>;
  /** Output id -> its text. */
  files: Record<string, string>;
}

const INSTANT = /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)$/;

/** The recorded world, moved so that its timeline ends now. */
function load(): Recording {
  const late = Date.now() - Date.parse((JSON.parse(recording) as Recording).now);
  const moved = JSON.parse(recording, (_key, value: unknown) =>
    typeof value === "string" && INSTANT.test(value) ? new Date(Date.parse(value) + late).toISOString() : value,
  ) as Recording;
  // Days carry no hour to move: the last one is today, wherever this runs.
  const days = (moved.answers["/api/usage"] as Usage).by_day;
  days.forEach((day, i) => {
    const at = new Date();
    at.setDate(at.getDate() - (days.length - 1 - i));
    day.date = [at.getFullYear(), at.getMonth() + 1, at.getDate()].map((n) => String(n).padStart(2, "0")).join("-");
  });
  return moved;
}

/** Who the machine is signed in as, for the plugins that find that out. */
const SIGNED_IN: Record<string, string> = { claude_code: "demo@example.com", codex: "demo@example.com", github_prs: "demo", feishu: "演示账号" };
/** The account that login is, for a plugin that has more than one. */
const MACHINE_ACCOUNT = "me";

const json = (body: unknown, status = 200) => HttpResponse.json(body as Row, { status });
const refuse = (status: number, code: string, message: string) => json({ error: { code, message } }, status);
const nothing = () => new HttpResponse(null, { status: 204 });

const OWNER: SessionEntry["speaker"] = { kind: "owner", id: "owner", name: "你" };
/** How a message carries a picture here; the server's lines name a file on its disk. */
const MENTION = /\n?\[received file: \/received\/web\/([^\]\n]+)\]/g;
const pictured = (text: string): Pick<SessionEntry, "text" | "pictures"> => {
  const pictures = [...text.matchAll(MENTION)].map(([, file]) => ({ name: file!.replace(/^\d+-/, ""), url: `/api/pictures/web/${encodeURIComponent(file!)}` }));
  return pictures.length ? { text: text.replace(MENTION, "").trim(), pictures } : { text };
};
const REPLY = "记下了，我这就去办。";
const SET_UP = "已按要求修改。";

export interface MockOptions {
  /** Start signed out, so the login page shows. */
  signedOut?: boolean;
  /** Start a new instance: no models, and nothing done yet. */
  fresh?: boolean;
  /** How long a Bot takes to answer, and between two pieces of its answer. */
  tickMs?: number;
}

/**
 * A server that starts from the recorded demo world and keeps what is written
 * to it. A `PUT` or `PATCH` without a rule of its own is laid over the answer
 * at the same path and over the row of the same id in the list above it.
 */
export class MockWorld {
  /** Every write so far, in order. */
  readonly writes: Array<{ method: string; path: string; body: unknown }> = [];
  readonly handlers: Array<HttpHandler | WebSocketHandler>;
  private readonly answers: Record<string, unknown>;
  private readonly files: Record<string, string>;
  private readonly pictures = new Map<string, Blob>();
  private readonly listeners = new Set<(frame: LiveDataFrame) => void>();
  private readonly timers = new Set<ReturnType<typeof setTimeout>>();
  private readonly tickMs: number;
  private signedIn: boolean;
  /** How to take back a setup change, unless it was changed again since. */
  private readonly undos = new Map<string, () => boolean>();
  private made = 0;
  private readonly signIns: Record<string, PluginAccount[]> = {};
  private readonly looked = new Set<string>();

  constructor(opts: MockOptions = {}) {
    const { answers, files } = load();
    const { "/api/asks?state=open": asks, ...rest } = answers;
    this.answers = { ...rest, "/api/asks": asks };
    this.files = files;
    if (opts.fresh) this.empty();
    this.signedIn = !opts.signedOut;
    this.tickMs = opts.tickMs ?? 700;
    this.handlers = [
      http.all("*/api/*", async ({ request }) => {
        const url = new URL(request.url);
        const path = url.pathname.replace(/^.*?(?=\/api\/)/, "");
        const picture = this.pictures.get(path);
        if (picture) return new HttpResponse(picture);
        if (request.method === "GET") return this.read(path, url.searchParams);
        if (path === "/api/pictures") return json(this.keepPicture(url.searchParams.get("name") ?? "", await request.blob()), 201);
        const text = await request.text();
        const body = (text ? JSON.parse(text) : {}) as Row;
        this.writes.push({ method: request.method, path, body });
        return this.write(request.method, path, body);
      }),
      http.get("*/files/:id", ({ params }) => {
        const text = this.files[String(params.id)];
        return text === undefined ? nothing() : HttpResponse.text(text);
      }),
      this.live(),
    ];
  }

  private empty() {
    this.change<ModelsConfig>("/api/models", { models: [], sources: [], default_model: "", default_picked: false });
    for (const path of ["/api/tasks", "/api/sessions", "/api/asks"]) this.set(path, { items: [], next_cursor: null });
    this.change<Overview>("/api/overview", { open_asks: [] });
    this.change("/api/owner/profile", { body_md: "" });
    for (const { id, included } of this.get<Items<Plugin>>("/api/plugins").items) this.lay<Plugin>(`/api/plugins/${id}`, { enabled: !!included });
  }

  get<T>(path: string): T {
    const found = this.answers[path];
    if (found === undefined) throw new Error(`the mock world has no ${path}`);
    return found as T;
  }

  set(path: string, answer: unknown) {
    this.answers[path] = answer;
  }

  /** Lays `fields` over what a path answers. */
  change<T>(path: string, fields: Partial<T>): T {
    const next = { ...this.get<T>(path), ...fields };
    this.set(path, next);
    return next;
  }

  onFrame(listener: (frame: LiveDataFrame) => void): () => void {
    this.listeners.add(listener);
    return () => void this.listeners.delete(listener);
  }

  emit(topic: string, op: LiveDataFrame["op"], data: unknown) {
    for (const listener of this.listeners) listener({ topic, op, data } as LiveDataFrame);
  }

  stop() {
    this.timers.forEach(clearTimeout);
    this.timers.clear();
    this.listeners.clear();
  }

  /** Someone says something in a conversation. */
  say(sessionId: string, said: Pick<SessionEntry, "speaker" | "text"> & Partial<SessionEntry>): SessionEntry {
    const page = this.get<Items<SessionEntry>>(`/api/sessions/${sessionId}/entries`);
    const seq = (page.items.at(-1)?.seq ?? 0) + 1;
    const entry = { id: `${sessionId}#${seq}`, seq, at: this.now(), session_id: sessionId, kind: "message", ...said } as SessionEntry;
    page.items = [...page.items, entry];
    this.emit(`session:${sessionId}`, "append", entry);
    return entry;
  }

  changeSession(sessionId: string, fields: Partial<Session>): Session {
    const session = this.lay<Session>(`/api/sessions/${sessionId}`, fields);
    this.emit(`session:${sessionId}`, "upsert", { session });
    this.emit("sessions", "upsert", { session });
    return session;
  }

  changeTask(taskId: string, fields: Partial<Task>): Task {
    const task = this.lay<Task>(`/api/tasks/${taskId}`, { updated_at: this.now(), ...fields });
    this.emit("tasks", "upsert", task);
    return task;
  }

  private stopTask(id: string): TaskStopped {
    const task = this.get<Task>(`/api/tasks/${id}`);
    const live = (w: Task["workers"][number]) => w.status === "running" || w.status === "waiting";
    const workers = task.workers.map((w) => (live(w) ? { ...w, status: "cancelled" } : w));
    this.changeTask(id, { state: "done", workers });
    this.changeSession(id, { status: "idle" });
    return { items: [id, ...task.workers.filter(live).map((w) => w.id)].map((one) => ({ id: one, goes_on: null })) };
  }

  private now() {
    return new Date().toISOString();
  }

  private later(ticks: number, run: () => void) {
    const timer = setTimeout(() => {
      this.timers.delete(timer);
      run();
    }, ticks * this.tickMs);
    this.timers.add(timer);
  }

  /** `change`, for the answer itself and its row in the list above it. */
  private lay<T>(path: string, fields: Partial<T>): T {
    const cut = path.lastIndexOf("/");
    const id = decodeURIComponent(path.slice(cut + 1));
    const list = this.answers[path.slice(0, cut)] as Partial<Items<Row>> | undefined;
    const isIt = (row: Row) => (row.id ?? row.file ?? row.plugin_id) === id;
    const row = list?.items?.find(isIt);
    const next = { ...row, ...(this.answers[path] as Row | undefined), ...fields } as Row;
    if (this.answers[path] !== undefined) this.set(path, next);
    if (list?.items) list.items = list.items.map((r) => (isIt(r) ? { ...r, ...fields } : r));
    return next as T;
  }

  private read(path: string, query: URLSearchParams) {
    if (!this.signedIn) {
      return path === "/api/auth/session" ? json({ authenticated: false, owner: null }, 401) : refuse(401, "unauthorized", "log in first");
    }
    if (path === "/api/tasks") return json({ items: this.tasks(query), next_cursor: null });
    if (path === "/api/plugins/found") return json({ items: this.found() });
    const accounts = /^\/api\/plugins\/([^/]+)\/accounts(?:\/([^/]+))?$/.exec(path);
    if (accounts) return this.readAccounts(accounts[1]!, accounts[2]);
    if (path.startsWith("/api/setup/")) return json(this.answers[path] ?? { session_id: null, changes: [] });
    if (path === "/api/search") {
      const q = query.get("q") ?? "";
      const found = this.get<Items<Session>>("/api/sessions").items.filter((s) => s.title.includes(q));
      return json({ items: found.map((s) => ({ id: s.id, title: s.title, subtitle: s.actor.name, state: s.status })) });
    }
    const found = this.answers[path];
    if (found !== undefined) return json(found);
    const cut = path.lastIndexOf("/");
    const over = path.slice(0, cut);
    const row = (this.answers[over] as Partial<Items<Row>> | undefined)?.items?.find((r) => r.id === decodeURIComponent(path.slice(cut + 1)));
    // Known, but nothing recorded of what is in it.
    if (!row && over.startsWith("/api/sessions/") && !path.endsWith("/preview") && this.read(over, query).status === 200) return json({ items: [] });
    return row ? json(row) : refuse(404, "not_found", `not in the recorded world: ${path}`);
  }

  private tasks(query: URLSearchParams): Task[] {
    const is = (key: string, value: unknown) => !query.has(key) || query.get(key) === String(value ?? "");
    return this.get<Items<Task>>("/api/tasks").items.filter(
      (t) =>
        (query.get("following") !== "true" || isFollowed(t)) &&
        (query.has("following") || t.archived === (query.get("archived") === "true")) &&
        is("state", t.state) &&
        is("bot_id", t.bot_id) &&
        is("project_id", t.project_id) &&
        (t.title + t.goal).includes(query.get("q") ?? ""),
    );
  }

  private write(method: string, path: string, body: Row) {
    if (path === "/api/auth/login") {
      if (!body.token) return refuse(401, "unauthorized", "bad token");
      this.signedIn = true;
      return json(this.get("/api/auth/session"));
    }
    if (path === "/api/auth/logout") {
      this.signedIn = false;
      return nothing();
    }
    if (!this.signedIn) return refuse(401, "unauthorized", "log in first");
    const [, , kind = "", id = "", part = "", ...rest] = path.split("/").map(decodeURIComponent);
    if (method === "POST" && kind === "setup") {
      return id === "changes" ? this.undoSetup(part) : json(this.setUp(id as SetupKind, part, body.text as string | undefined));
    }
    switch (`${method} ${kind}${part ? `/${part}` : ""}`) {
      case "POST asks/answer":
        return json(this.answer(id, body as AskAnswer));
      case "POST tasks":
        return json(this.openTask(body as unknown as TaskCreate), 201);
      case "POST tasks/stop":
        return json(this.stopTask(id));
      case "PATCH tasks":
        return json(this.changeTask(id, body as Partial<Task>));
      case "POST sessions/messages":
        return json(this.take(id, String(body.text)), 202);
      case "POST sessions/read":
        return json(this.changeSession(id, { unread: !body.read }));
      case "POST sessions/stop":
        return json(this.changeSession(id, { status: "idle", open_asks: [] }));
      case "PATCH sessions":
        return json(this.changeSession(id, body as Partial<Session>));
      case "POST outputs/comments":
        return json(this.comment(id, body as { version?: number; comments: OutputComment[] }), 201);
      case "POST agents":
        return json(this.makeBot(body), 201);
      case "POST agents/forgotten-memories":
        return json(this.forget(id, body.files as string[]));
      case "PUT owner":
        return json(this.lay(path, { body_md: body.content }));
      case "PATCH agents":
        return json(this.changeBot(id, body));
      case "PATCH agents/plugins":
        return json(this.grant(id, rest[0]!, body as { on?: boolean; actions?: Record<string, ActionMode>; values?: Row }));
      case "POST outputs/versions":
        return json(this.saveOutput(id, body as { text?: string; restore?: number }), 201);
      case "PUT plugins/settings":
        return json(this.saveSettings(path, body));
      case "POST plugins/enable":
      case "POST plugins/disable":
        return json(this.lay(`/api/plugins/${id}`, { enabled: part === "enable" }));
      case "POST models":
        return json(this.refreshModels());
      case "PUT models":
        return json(id === "context-window" ? this.sizeModel(body as { model: string; tokens: number | null }) : this.pickModel(body, id === "usual"));
      case "POST plugins/reload":
        return json(this.lay(`/api/plugins/${id}`, { error: false, sub: null }));
      case "POST plugins/connect":
        return json(this.connect(id));
      case "POST plugins/accounts":
        return json(this.signIn(id, rest[0]!));
    }
    if (method === "DELETE" && kind === "plugins" && part === "accounts") {
      const one = this.accountsOf(id).find((a) => a.name === rest[0])!;
      one.sign_in = null;
      return json(one);
    }
    if (method === "DELETE") return this.remove(path);
    if ((method === "PUT" || method === "PATCH") && this.read(path, new URLSearchParams()).status === 200) {
      return json(this.lay(path, body));
    }
    return refuse(404, "not_found", `the mock world does not take ${method} ${path}`);
  }

  private remove(path: string) {
    const cut = path.lastIndexOf("/");
    const id = decodeURIComponent(path.slice(cut + 1));
    const list = this.answers[path.slice(0, cut)] as Partial<Items<Row>> | undefined;
    if (list?.items) list.items = list.items.filter((r) => (r.id ?? r.file) !== id);
    delete this.answers[path];
    return nothing();
  }

  private missing(pluginId: string): string[] {
    const now = this.answers[`/api/plugins/${pluginId}/settings`] as PluginSettings | undefined;
    const blank = (now?.fields ?? []).filter((f) => f.required && !now!.values[String(f.key)]);
    const unsaid = (now?.secret_fields ?? []).filter((f) => f.required && !now!.secrets_configured?.includes(String(f.key)));
    return [...blank, ...unsaid].map((f) => String(f.key));
  }

  private connect(pluginId: string): PluginCheck {
    const missing = this.missing(pluginId);
    const plugin = missing.length ? this.get<PluginDetail>(`/api/plugins/${pluginId}`) : this.lay<Plugin>(`/api/plugins/${pluginId}`, { enabled: true });
    return { plugin, ok: !missing.length, text: missing.length ? `未填写：${missing.join("、")}` : "可用", missing };
  }

  accountsOf(pluginId: string): PluginAccount[] {
    const { manifest } = this.get<PluginDetail>(`/api/plugins/${pluginId}`);
    const declared = ((manifest as Row).accounts ?? []) as Array<{ name: string; title: string; description?: string; action?: string }>;
    return (this.signIns[pluginId] ??= declared.map(({ name, title, description = "", action = "登录" }) => {
      const account = (name === MACHINE_ACCOUNT && SIGNED_IN[pluginId]) || null;
      return { name, title, description, action, ok: !!account, text: "", incomplete: false, account, sign_in: null };
    }));
  }

  /** Whoever looks at one that waits finds it confirmed the second time. */
  private readAccounts(pluginId: string, name?: string) {
    const accounts = this.accountsOf(pluginId);
    if (name === undefined) return json({ items: accounts });
    const one = accounts.find((a) => a.name === name)!;
    const asked = `${pluginId}/${name}`;
    if (one.sign_in?.state === "waiting" && !this.looked.delete(asked)) this.looked.add(asked);
    else if (one.sign_in?.state === "waiting") {
      Object.assign(one, { ok: true, account: "Prakta", sign_in: { state: "done", url: null, text: "", expires_at: null } });
      this.lay<Plugin>(`/api/plugins/${pluginId}`, { enabled: true });
    }
    return json(one);
  }

  signIn(pluginId: string, name: string): PluginAccount {
    const one = this.accountsOf(pluginId).find((a) => a.name === name)!;
    one.sign_in = { state: "waiting", url: "https://example.com/confirm", text: "确认名称和权限", expires_at: Date.now() / 1000 + 600 };
    this.emit("plugins", "upsert", { items: this.get<Items<Plugin>>("/api/plugins").items });
    return one;
  }

  private found(): PluginCheck[] {
    return this.get<Items<Plugin>>("/api/plugins")
      .items.filter((p) => !p.enabled && SIGNED_IN[p.id])
      .map((plugin) => ({ plugin, ok: true, text: "可用", account: SIGNED_IN[plugin.id] }));
  }

  /** The relay lists its models once it has an address and a key. */
  private refreshModels(): ModelsConfig {
    const now = this.get<ModelsConfig>("/api/models");
    if (this.missing("model_relay").length || now.models.some((m) => m.source === "model_relay")) return now;
    const models = ["example-mini", "example-large", "example-code"].map((id) => ({ id, title: id, source: "model_relay", usual: false, context_window: null, context_window_from: null }));
    return this.change<ModelsConfig>("/api/models", {
      models: [...now.models, ...models],
      sources: [{ id: "model_relay", title: "模型中转站", plugin_id: "model_relay", icon: "relay", error: null, model_count: models.length }, ...now.sources.filter((s) => s.id !== "model_relay")],
      suggested_model: "example-large",
    });
  }

  private sizeModel({ model, tokens }: { model: string; tokens: number | null }): ModelsConfig {
    const models = this.get<ModelsConfig>("/api/models").models.map((m) =>
      m.id === model ? { ...m, context_window: tokens, context_window_from: tokens ? ("owner" as const) : null } : m,
    );
    return this.change<ModelsConfig>("/api/models", { models });
  }

  private pickModel(body: { model?: string; effort?: ModelsConfig["default_effort"]; usual?: boolean }, usual: boolean): ModelsConfig {
    const now = this.get<ModelsConfig>("/api/models");
    return this.change<ModelsConfig>(
      "/api/models",
      usual
        ? { models: now.models.map((m) => (m.id === body.model ? { ...m, usual: !!body.usual } : m)) }
        : { default_model: body.model ?? now.default_model, default_effort: body.effort ?? now.default_effort, default_picked: now.default_picked || !!body.model },
    );
  }

  private saveSettings(path: string, values: Row): PluginSettings {
    const now = this.get<PluginSettings>(path);
    const secret = new Set((now.secret_fields ?? []).map((f) => f.key));
    const configured = new Set(now.secrets_configured);
    const kept: Row = { ...now.values };
    for (const [key, value] of Object.entries(values)) {
      if (!secret.has(key)) kept[key] = value ?? now.fields?.find((f) => f.key === key)?.default;
      else if (value) configured.add(key);
      else configured.delete(key);
    }
    const next = this.change<PluginSettings>(path, { values: kept as PluginSettings["values"], secrets_configured: [...configured] });
    const id = path.split("/").at(-2)!;
    this.lay<Plugin>(`/api/plugins/${id}`, { needs_configuration: !!this.missing(id).length });
    return next;
  }

  private makeBot({ persona, ...fields }: Row): AgentDetail {
    const id = `bot-new-${++this.made}`;
    const like = this.get<AgentDetail>("/api/agents/review");
    const agent = { ...like, icon: "auto", description: "", color: "teal", ...fields, id, dm_session_id: `dm-${id}`, skills: [], memory: { total_count: 0 } } as AgentDetail;
    const row: Partial<AgentDetail> = { ...agent };
    delete row.soul;
    delete row.memory;
    this.set(`/api/agents/${id}`, { ...agent, soul: { ...like.soul!, path: `agents/${id}/SOUL.md`, body_md: String(persona ?? "") } });
    for (const part of ["plugins", "chats"]) this.set(`/api/agents/${id}/${part}`, structuredClone(this.get(`/api/agents/review/${part}`)));
    this.set(`/api/agents/${id}/memories`, { ...this.get<MemoryList>("/api/agents/review/memories"), items: [], total: 0 });
    this.get<Items<Row>>("/api/agents").items.push(row);
    const tree = this.get<Tree>("/api/tree");
    const at = tree.agents.find((a) => a.agent.id === "review")!;
    this.emit("tree", "upsert", this.change<Tree>("/api/tree", { agents: [...tree.agents, { ...at, agent: row as Agent, scheduled_sessions: [], dm: null }] }));
    return this.get<AgentDetail>(`/api/agents/${id}`);
  }

  private changeBot(id: string, { persona, ...fields }: Row): AgentDetail {
    const bot = this.lay<AgentDetail>(`/api/agents/${id}`, fields as Partial<AgentDetail>);
    if (persona === undefined) return bot;
    return this.change<AgentDetail>(`/api/agents/${id}`, { soul: { ...bot.soul!, body_md: String(persona) } });
  }

  private forget(botId: string, files: string[]) {
    const path = `/api/agents/${botId}/memories`;
    const now = this.get<MemoryList>(path);
    const items = now.items.filter((m) => !files.includes(m.file));
    this.change<MemoryList>(path, { items, total: items.length });
    return { forgotten: now.items.length - items.length };
  }

  private grant(botId: string, pluginId: string, set: { on?: boolean; actions?: Record<string, ActionMode>; values?: Row }): AgentPlugin {
    const list = this.get<Items<AgentPlugin>>(`/api/agents/${botId}/plugins`);
    const now = list.items.find((p) => p.plugin_id === pluginId)!;
    const next: AgentPlugin = {
      ...now,
      on: set.on ?? now.on,
      actions: now.actions.map((a) => ({ ...a, mode: set.actions?.[a.id.slice(pluginId.length + 1)] ?? a.mode })),
      values: { ...now.values, ...set.values } as AgentPlugin["values"],
    };
    list.items = list.items.map((p) => (p === now ? next : p));
    return next;
  }

  private answer(askId: string, given: AskAnswer) {
    const open = this.get<Items<Ask>>("/api/asks");
    const asked = open.items.find((a) => a.id === askId)!;
    const option = given.option_index;
    // Without its picture an answer is told by the picture's name.
    const said = given.text?.replace(MENTION, (_, file: string) => ` ${file.replace(/^\d+-/, "")}`).trim();
    const ask: Ask = {
      ...asked,
      state: "answered",
      answered_at: this.now(),
      answer: option === undefined ? { kind: "text", text: said } : { kind: "option", option_index: option, text: said },
    };
    open.items = open.items.filter((a) => a.id !== askId);
    const overview = this.get<Overview>("/api/overview");
    this.set("/api/overview", { ...overview, open_asks: open.items });
    this.change<Tree>("/api/tree", { open_ask_count: open.items.length });
    this.emit("asks", "upsert", ask);
    if (this.answers[`/api/tasks/${ask.session_id}`]) this.changeTask(ask.session_id, { state: "running", started_at: this.now() });
    if (this.answers[`/api/sessions/${ask.session_id}/entries`]) {
      if (given.text !== undefined) this.say(ask.session_id, { speaker: OWNER, ...pictured(given.text), ask_id: askId });
      const { fields } = ask;
      const setUp = ask.session_id.startsWith("setup-") && fields && !this.missing(fields.plugin_id).length;
      if (setUp) this.goOn(ask.session_id, SET_UP, () => this.changeSubject("plugin", fields.plugin_id, ""));
      else this.goOn(ask.session_id);
    }
    return { ask, sessions: [] };
  }

  private keepPicture(name: string, content: Blob) {
    const mention = `[received file: /received/web/${++this.made}-${name}]`;
    const [picture] = pictured(mention).pictures!;
    this.pictures.set(picture!.url, content);
    this.writes.push({ method: "POST", path: "/api/pictures", body: { name, size: content.size } });
    return { ...picture!, mention };
  }

  private openTask(asked: TaskCreate): Task {
    const id = `k-new-${++this.made}`;
    const bot = asked.bot_id ?? "main";
    const at = this.now();
    const said = pictured(asked.prompt);
    const task: Task = {
      id,
      title: asked.title ?? (said.text || said.pictures![0]!.name).slice(0, 20),
      goal: said.text!,
      bot_id: bot,
      state: "running",
      seen: true,
      pinned: false,
      archived: false,
      project_id: asked.project_id ?? null,
      result: null,
      workers: [],
      outputs: [],
      created_at: at,
      updated_at: at,
      started_at: at,
    };
    this.get<Items<Session>>("/api/sessions").items.unshift(this.openSession(id, bot, task.title));
    this.set(`/api/tasks/${id}`, task);
    this.get<Items<Task>>("/api/tasks").items.unshift(task);
    this.emit("tasks", "upsert", task);
    this.take(id, asked.prompt);
    return task;
  }

  private openSession(id: string, bot: string, title: string): Session {
    const main = this.get<Session>("/api/sessions/dm-main");
    const actor = this.get<Items<Session>>("/api/sessions").items.find((s) => s.agent_id === bot)?.actor ?? main.actor;
    const at = this.now();
    const session = { ...main, id, title, actor, agent_id: bot, main_chat: false, thing_id: id, root_session_id: id, created_at: at, updated_at: at, unread: false };
    for (const part of ["outputs", "views", "memories", "action-runs"]) this.set(`/api/sessions/${id}/${part}`, { items: [] });
    this.set(`/api/sessions/${id}/entries`, { items: [], next_cursor: null, prev_cursor: null });
    this.set(`/api/sessions/${id}`, session);
    return session;
  }

  /** The owner tells the main Bot what to set up; it writes that in, or turns the plugin on. */
  private setUp(kind: SetupKind, id: string, text?: string): Setup {
    const path = `/api/setup/${kind}/${encodeURIComponent(id)}`;
    const sessionId = `setup-${kind}-${id}`;
    const setup = (this.answers[path] ?? { session_id: sessionId, changes: [] }) as Setup;
    if (!this.answers[path]) this.openSession(sessionId, "main", id);
    this.set(path, setup);
    this.say(sessionId, { speaker: OWNER, ...pictured(text ?? `配置「${this.nameOf(kind, id)}」`) });
    const missing = kind === "plugin" ? this.missing(id) : [];
    if (missing.length) this.goOn(sessionId, "需要先填写以下设置。", () => this.askFor(sessionId, id, missing));
    else this.goOn(sessionId, SET_UP, () => this.changeSubject(kind, id, text ?? ""));
    return setup;
  }

  private askFor(sessionId: string, pluginId: string, keys: string[]) {
    const open = this.get<Items<Ask>>("/api/asks");
    const ask: Ask = {
      id: `ask-new-${++this.made}`,
      source: "conversation",
      session_id: sessionId,
      thing_id: null,
      question: `填写「${this.nameOf("plugin", pluginId)}」的设置`,
      options: [],
      allow_text: true,
      fields: { plugin_id: pluginId, keys },
      state: "open",
      created_at: this.now(),
    };
    open.items = [...open.items.filter((a) => a.session_id !== sessionId), ask];
    this.emit("asks", "upsert", ask);
    return [ask.id];
  }

  private nameOf(kind: SetupKind, id: string): string {
    if (kind === "skill") return this.get<Items<Skill>>("/api/skills").items.find((s) => s.id === id)!.title;
    return this.get<{ name: string }>(kind === "bot" ? `/api/agents/${id}` : `/api/plugins/${id}`).name;
  }

  private changeSubject(kind: SetupKind, id: string, wish: string) {
    const at = { bot: `/api/agents/${id}`, plugin: `/api/plugins/${id}`, skill: `/api/skills/${encodeURIComponent(id)}/files/SKILL.md` }[kind];
    const state = (): SetupChange["fields"][number] => {
      if (kind === "plugin") return { key: "enabled", title: "状态", before: "", after: this.get<Plugin>(at).enabled ? "已启用" : "已停用" };
      const text = kind === "bot" ? (this.get<AgentDetail>(at).soul?.body_md ?? "") : this.get<{ content: string }>(at).content;
      return { key: "text", title: kind === "bot" ? "指令" : "步骤", before: "", after: text, long: true };
    };
    const write = (value: string) => {
      if (kind === "plugin") this.lay<Plugin>(at, { enabled: value === "已启用" });
      else if (kind === "bot") this.changeBot(id, { persona: value });
      else this.change<{ content: string }>(at, { content: value });
    };
    const before = state();
    const fresh = `## 职责\n${wish}\n\n## 工作方式\n- 先给结论，再说明依据\n- 信息不足时先询问\n`;
    write(kind === "plugin" ? "已启用" : before.after.trim() ? `${before.after.trimEnd()}\n- ${wish}\n` : fresh);
    const after = { ...state(), before: before.after };
    if (after.before === after.after) return;
    const change: SetupChange = { id: `change-${++this.made}`, session_id: `setup-${kind}-${id}`, at: this.now(), undone: false, fields: [after] };
    this.undos.set(change.id, () => {
      if (state().after !== after.after) return false;
      write(after.before);
      return true;
    });
    const path = `/api/setup/${kind}/${encodeURIComponent(id)}`;
    this.change<Setup>(path, { changes: [change, ...this.get<Setup>(path).changes] });
    this.emit("setup", "upsert", { kind, subject_id: id });
  }

  private undoSetup(changeId: string): Response {
    if (!this.undos.get(changeId)?.()) return refuse(409, "conflict", "之后又改过：指令");
    const path = Object.keys(this.answers).find((p) => p.startsWith("/api/setup/") && this.get<Setup>(p).changes.some((c) => c.id === changeId))!;
    const changes = this.get<Setup>(path).changes.map((c) => (c.id === changeId ? { ...c, undone: true } : c));
    this.change<Setup>(path, { changes });
    const [, , , kind, id = ""] = path.split("/").map(decodeURIComponent);
    this.emit("setup", "upsert", { kind, subject_id: id });
    return json(changes.find((c) => c.id === changeId));
  }

  /** The owner's message goes in, and the Bot goes on. */
  private take(sessionId: string, text: string) {
    const entry = this.say(sessionId, { speaker: OWNER, ...pictured(text) });
    this.goOn(sessionId);
    return { entry };
  }

  /** The Bot works for a moment, and its words stream in. */
  private goOn(sessionId: string, reply = REPLY, done?: () => string[] | void) {
    const { actor } = this.changeSession(sessionId, { status: "running" });
    const looked = { name: "Read", arg: "README.md", status: "completed" as const };
    this.say(sessionId, { kind: "tool", speaker: actor, text: null, tools: [looked] });
    const half = Math.ceil(reply.length / 2);
    [reply.slice(0, half), reply.slice(half)].forEach((piece, i) =>
      this.later(i + 1, () =>
        this.emit(`session:${sessionId}`, "upsert", { session_id: sessionId, partial: { type: "said", text: piece }, reset: i === 0 }),
      ),
    );
    this.later(3, () => {
      this.say(sessionId, { speaker: actor, text: reply });
      const asks = done?.() ?? [];
      this.changeSession(sessionId, { status: asks.length ? "waiting" : "idle", open_asks: asks });
      if (this.answers[`/api/tasks/${sessionId}`]) this.changeTask(sessionId, { state: "done", result: reply, seen: false, done_at: this.now() });
    });
  }

  private comment(outputId: string, { comments }: { version?: number; comments: OutputComment[] }) {
    const output = this.get<OutputDetail>(`/api/outputs/${outputId}`);
    const text = comments.map((c) => c.text).join("\n");
    return this.take(output.session_id, `关于「${output.title}」：${text}`);
  }

  /** A new version of an output: words given, or those of an older one. */
  saveOutput(outputId: string, { text, restore }: { text?: string; restore?: number }): OutputDetail {
    const path = `/api/outputs/${outputId}`;
    const now = this.get<OutputDetail>(path);
    const from = now.versions.find((v) => v.version === (restore ?? now.version))!;
    const version = now.version + 1;
    const file = `${outputId}-${version}`;
    this.files[file] = text ?? this.files[from.url.split("/").pop()!]!;
    const made = { ...from, version, from_version: restore ?? null, created_at: this.now(), url: `/files/${file}` };
    const next = this.change<OutputDetail>(path, { version, versions: [...now.versions, made] });
    this.emit("outputs", "upsert", { id: outputId, session_id: now.session_id } as Output);
    return next;
  }

  private snapshot(topic: string): unknown {
    if (topic === "tree" || topic === "overview") return this.get(`/api/${topic}`);
    if (topic === "asks") return this.get<Items<Ask>>("/api/asks").items;
    if (topic === "sessions") return this.get("/api/sessions");
    if (topic === "tasks") return { items: this.tasks(new URLSearchParams({ following: "true" })) };
    const id = topic.replace(/^session:/, "");
    const session = this.answers[`/api/sessions/${id}`];
    return session && { session, ...this.get<Items<SessionEntry>>(`/api/sessions/${id}/entries`) };
  }

  private live(): WebSocketHandler {
    return ws.link(/\/api\/live$/).addEventListener("connection", ({ client }) => {
      const topics = new Set<string>();
      const send = (message: unknown) => client.send(JSON.stringify(message));
      const off = this.onFrame((frame) => topics.has(frame.topic) && send(frame));
      client.addEventListener("message", (event) => {
        const message = JSON.parse(String(event.data)) as LiveClientMessage;
        if (message.op === "ping") send({ op: "pong" });
        if (message.op === "unsubscribe") message.topics.forEach((t) => topics.delete(t));
        if (message.op !== "subscribe") return;
        for (const topic of message.topics) {
          topics.add(topic);
          send({ topic, op: "snapshot", data: this.snapshot(topic) ?? null });
        }
      });
      client.addEventListener("close", off);
    });
  }
}
