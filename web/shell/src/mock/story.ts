import type { ActorRef, Ask, AskAnswer, Session, SessionCreate, SessionEntry, ToolCall } from "../api/types";
import type { MockDb } from "./db";

// Scripted behaviour of the mock world, replaying the prototype's flows
// (demo-flows C1-C5): what happens after an answer, a message or a new session.

const OWNER: ActorRef = { kind: "owner", id: "owner", name: "你" };

const CANNED: Record<string, string> = {
  main: "好，我来办，有结果告诉你。",
  cs: "好，记下了，之后照这个回。",
  work: "好，照你说的来。",
  review: "好，下次按这个看。",
};

const GENERIC_SCRIPT: ToolCall[] = [
  { name: "Read", arg: "README.md", status: "completed", result: "86 行" },
  { name: "Grep", arg: '"quota" .', status: "completed", result: "14 处" },
  { name: "Read", arg: "web/quota.tsx", status: "completed", result: "120 行" },
  { name: "Edit", arg: "web/quota.tsx +9 −1", status: "completed" },
  { name: "Bash", arg: "make check", status: "running" },
  { name: "Bash", arg: "make check", status: "completed", result: "42 passed" },
];

export class Story {
  private timers = new Set<ReturnType<typeof setTimeout>>();

  constructor(
    private readonly db: MockDb,
    /** One prototype "tick" (2.4 s); tests and e2e shorten it. */
    private readonly tickMs: number,
  ) {}

  stop() {
    this.timers.forEach((t) => clearTimeout(t));
    this.timers.clear();
  }

  private later(ms: number, fn: () => void) {
    const t = setTimeout(() => {
      this.timers.delete(t);
      fn();
    }, ms);
    this.timers.add(t);
  }

  private ticks(steps: Array<() => void>, startTicks = 1) {
    steps.forEach((fn, i) => this.later((startTicks + i) * this.tickMs, fn));
  }

  /* ------------------------------ answers ------------------------------ */

  answer(askId: string, body: AskAnswer): { ask: Ask; sessions: Session[] } | undefined {
    const db = this.db;
    const ask = db.asks.get(askId);
    if (!ask) return undefined;
    if (ask.state !== "open") return { ask, sessions: [] };
    const label =
      body.option_index != null ? (ask.options[body.option_index]?.label ?? "") : (body.text ?? "").trim();
    const answered: Ask = {
      ...ask,
      state: "answered",
      answered_at: db.now(),
      answer: {
        kind: body.option_index != null ? "option" : "text",
        option_index: body.option_index ?? null,
        text: label,
        at: db.now(),
        by: OWNER,
      },
    };
    db.updateAsk(answered);
    if (askId === "a502") this.answer502(body.option_index ?? -1, label);
    else if (askId === "ajia") this.answerJia(answered, body.option_index ?? -1, label);
    else this.genericAnswer(answered, label);
    db.publishDerived();
    const touched = [ask.session_id, ...(ask.also_shown_in ?? [])]
      .map((id) => db.sessions.get(id))
      .filter((s): s is Session => !!s);
    return { ask: answered, sessions: touched };
  }

  private answer502(option: number, label: string) {
    const db = this.db;
    const cs = db.sessions.get("cs-group")!.actor;
    if (option !== 0) {
      db.updateSession("cs-group", { status: "idle" });
      db.updateSession("w502", { status: "idle", state_text: "先不合，留着" });
      db.answerTrace("a502", label, false);
      this.stream("cs-group", cs, option === 1 ? "好，先不合。分支留着，要合的时候说一声。" : "好，按你说的办。", true);
      return;
    }
    const tell = "可以合了：合并 PR #41，然后部署。";
    db.updateSession("cs-group", { status: "idle" });
    db.updateSession("w502", { status: "running", state_text: null, now: "gh pr merge 41 --squash" });
    db.append("cs-group", {
      speaker: cs,
      kind: "handoff",
      text: tell,
      handoff: { direction: "send", to_session_id: "w502", to_agent_id: null },
      side_talk: true,
    });
    db.append("w502", { speaker: cs, kind: "message", text: tell, side_talk: false });
    db.step("w502", { name: "Bash", arg: "gh pr merge 41 --squash", status: "running" });
    db.answerTrace("a502", label, true);
    db.setThingStatus("t502", "running");
    this.setPr("在合并");
    this.ticks([
      () => db.step("w502", { name: "Bash", arg: "gh pr merge 41 --squash", status: "completed", result: "合并了" }),
      () => db.step("w502", { name: "Bash", arg: "make deploy", status: "running" }),
      () => db.step("w502", { name: "Bash", arg: "make deploy", status: "completed", result: "relay 已重启" }),
      () =>
        db.step("w502", {
          name: "Bash",
          arg: "relaydesk logs --since 2m --status 502",
          status: "completed",
          result: "0 条",
        }),
      () => this.finish502(),
    ]);
  }

  private finish502() {
    const db = this.db;
    const cs = db.sessions.get("cs-group")!.actor;
    const cc = db.sessions.get("w502")!.actor;
    const said = "合并了，已部署。重启后没有新的 502。";
    db.finishTool("w502");
    db.append("w502", { speaker: cc, kind: "message", text: said, side_talk: false });
    db.updateSession("w502", { status: "done", state_text: "合并了", now: null, ended_at: db.now() });
    db.append("cs-group", {
      speaker: cs,
      kind: "handoff",
      text: said,
      handoff: { direction: "inbox", from_session_id: "w502", from_agent_id: null },
      side_talk: true,
    });
    db.append("cs-group", {
      speaker: cs,
      kind: "message",
      text: "修好了，已经上线，再有问题叫我。",
      visible_in_chat: true,
      side_talk: false,
    });
    db.updateSession("cs-group", { status: "idle" });
    db.setThingStatus("t502", "done");
    this.setPr("合并了");
    db.cards = {
      items: db.cards.items.map((c) =>
        c.descriptor.id === "pr" ? { ...c, data: { type: "rows", rows: [] } as unknown as typeof c.data } : c,
      ),
    };
    db.prependDone({
      title: "修 502",
      actor: cs,
      result: "合并了，已部署，回了群里",
      session_id: "cs-group",
    } as never);
    db.publishDerived();
    this.later(Math.round(this.tickMs * 1.1), () => {
      db.append("cs-group", {
        speaker: { kind: "person", id: "p:user1", name: "@user1" },
        kind: "message",
        text: "好了，谢谢",
        visible_in_chat: true,
        side_talk: false,
      });
    });
  }

  private setPr(text: string) {
    const db = this.db;
    const panel = db.panels.get("w502-pr");
    if (panel?.data.type === "rows") {
      const rows = panel.data.rows.map((r) => (r.text === "状态" ? { ...r, aside: text } : r));
      db.panels.set("w502-pr", { ...panel, data: { ...panel.data, rows } });
    }
    db.publishSession(db.sessions.get("w502")!);
  }

  private answerJia(ask: Ask, option: number, label: string) {
    const db = this.db;
    const work = db.sessions.get("work-jia")!.actor;
    if (option === 0) {
      db.append("work-jia", { speaker: work, kind: "message", text: ask.draft ?? "", visible_in_chat: true, side_talk: false });
      db.append("work-jia", { speaker: work, kind: "note", text: "发出去了", side_talk: false });
      db.prependDone({ title: "回客户甲", actor: work, result: "发出去了", session_id: "work-jia" } as never);
      db.answerTrace("ajia", label, true);
    } else if (option === 1) {
      db.append("work-jia", { speaker: work, kind: "note", text: "没回", side_talk: false });
      db.answerTrace("ajia", label, false);
    } else {
      this.stream("work-jia", work, "好，我照这个重写一版给你看。", true);
    }
    db.updateSession("work-jia", { status: "idle" });
  }

  private genericAnswer(ask: Ask, label: string) {
    const s = this.db.sessions.get(ask.session_id);
    if (!s) return;
    this.db.updateSession(s.id, { status: "idle" });
    this.stream(s.id, s.actor, label ? "好，按你说的办。" : "好。", s.place.kind === "chat");
  }

  /* ------------------------------ messages ----------------------------- */

  message(sessionId: string, text: string): SessionEntry | undefined {
    const db = this.db;
    const s = db.sessions.get(sessionId);
    if (!s) return undefined;
    const chat = s.place.kind === "chat";
    const entry = db.append(sessionId, { speaker: OWNER, kind: "message", text, side_talk: chat });
    if (s.kind === "conversation") db.updateSession(sessionId, { status: "running" });
    const reply =
      s.actor.kind === "worker"
        ? (db.workers.find((w) => w.id === s.actor.id)?.canned_reply ?? "好。")
        : (CANNED[s.actor.id] ?? "好。");
    this.later(450, () => this.stream(sessionId, s.actor, reply, chat));
    return entry;
  }

  /** A reply streamed as the server does: partials, then the recorded entry. */
  stream(sessionId: string, speaker: ActorRef, text: string, sideTalk: boolean) {
    const db = this.db;
    const conversation = db.sessions.get(sessionId)?.kind === "conversation";
    if (conversation) db.updateSession(sessionId, { status: "running" });
    let n = 0;
    const charMs = Math.max(4, Math.round((34 * this.tickMs) / 2400));
    const step = () => {
      const next = Math.min(text.length, n + 2);
      db.partial(sessionId, "said", text.slice(n, next), n === 0);
      n = next;
      if (n < text.length) {
        this.later(charMs, step);
        return;
      }
      db.append(sessionId, { speaker, kind: "message", text, side_talk: sideTalk });
      if (conversation) db.updateSession(sessionId, { status: "idle" });
    };
    this.later(charMs, step);
  }

  /* ------------------------------ sessions ----------------------------- */

  create(body: SessionCreate): Session {
    const db = this.db;
    const id = `n${Date.now().toString(36)}`;
    const now = db.now();
    let session: Session;
    if (body.kind === "worker") {
      const w = db.workers.find((x) => x.id === body.worker) ?? db.workers[0]!;
      const branch =
        body.branch && body.branch.mode === "existing"
          ? body.branch.name
          : (body.branch?.name ?? `wip-${Math.floor(Math.random() * 90 + 10)}`);
      session = {
        id,
        kind: "worker",
        title: body.prompt.slice(0, 18),
        actor: { kind: "worker", id: w.id, name: w.name, icon: w.icon },
        place: { kind: "branch", project_id: body.project_id ?? null, branch },
        status: "running",
        state_text: null,
        started_by: OWNER,
        start_source: "owner",
        thing_id: null,
        created_at: now,
        updated_at: now,
        open_asks: [],
        worker: w.id,
        project_id: body.project_id ?? null,
        branch,
        model: body.model ?? w.default_model ?? null,
        effort: body.effort ?? null,
        read_only: body.read_only ?? false,
        now: "在看代码",
        elapsed_minutes: 0,
      } as Session;
    } else {
      const a = db.agents.find((x) => x.id === body.agent_id) ?? db.agents[0]!;
      session = {
        id,
        kind: "conversation",
        title: body.prompt.slice(0, 18),
        actor: { kind: "agent", id: a.id, name: a.name, color: a.color, icon: a.icon },
        place: { kind: "job" },
        status: "running",
        started_by: OWNER,
        start_source: "owner",
        thing_id: null,
        created_at: now,
        updated_at: now,
        open_asks: [],
        agent_id: a.id,
      } as Session;
    }
    db.sessions.set(id, session);
    db.entries.set(id, []);
    db.append(id, { speaker: OWNER, kind: "message", text: body.prompt, side_talk: false });
    db.step(id, { name: "Read", arg: "README.md", status: "running" });
    this.addToTree(session);
    db.publishDerived();
    this.ticks(GENERIC_SCRIPT.map((st) => () => db.step(id, st)), 2);
    return db.sessions.get(id)!;
  }

  stopSession(id: string): Session | undefined {
    const db = this.db;
    if (!db.sessions.has(id)) return undefined;
    db.finishTool(id);
    db.updateSession(id, { status: "cancelled", state_text: "停了", now: null, ended_at: db.now() });
    db.publishDerived();
    return db.sessions.get(id);
  }

  private addToTree(s: Session) {
    const db = this.db;
    const row = {
      id: s.id,
      title: s.kind === "worker" ? (s.place.branch ?? s.title) : s.title,
      kind: s.kind,
      status: s.status,
      state_text: null,
      channel: null,
      is_group: false,
      icon: null,
      time_label: s.created_at.slice(11, 16),
      today: true,
      open_asks: 0,
      worker: s.kind === "worker" ? s.actor.id : null,
      branch: s.place.branch ?? null,
      now: s.now ?? null,
      changes: null,
    };
    if (s.kind === "worker" && s.place.project_id) {
      db.tree = {
        ...db.tree,
        projects: db.tree.projects.map((p) => {
          if (p.project.id !== s.place.project_id) return p;
          const name = row.branch!;
          const existing = p.branches.find((b) => b.name === name);
          // One worktree hosts many sessions: aggregate into `sessions` instead
          // of appending a duplicate branch row per worker (mirrors the backend).
          const prior = existing?.sessions?.length
            ? existing.sessions
            : existing?.session
              ? [existing.session]
              : [];
          const sessions = [row, ...prior.filter((x) => x.id !== row.id)];
          const branch = {
            id: `${p.project.id}/${name}`,
            name,
            listed_as: "live" as const,
            session: row,
            sessions,
            changes: existing?.changes ?? null,
            open_asks: existing?.open_asks ?? 0,
          };
          return {
            ...p,
            project: { ...p.project, tier: "active" },
            branches: existing ? p.branches.map((b) => (b.name === name ? branch : b)) : [...p.branches, branch],
          };
        }),
        quiet_projects: db.tree.quiet_projects?.filter((q) => q.id !== s.place.project_id),
      } as typeof db.tree;
    } else if (s.kind === "conversation") {
      db.tree = {
        ...db.tree,
        agents: db.tree.agents.map((a) => (a.agent.id === s.actor.id ? { ...a, sessions: [...a.sessions, row] } : a)),
      } as typeof db.tree;
    }
  }
}
