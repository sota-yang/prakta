import http from "node:http";
import type { AddressInfo } from "node:net";

export interface Asked {
  model: string;
  reasoning_effort?: string;
  messages: Array<{ role: string; content: unknown }>;
}

/** A model relay with an OpenAI chat format: it repeats what was said last, and takes no `max` for one model. */
export async function startRelay(key: string, models: string[], withoutMax: string) {
  const asked: Asked[] = [];
  const server = http.createServer((request, response) => {
    let raw = "";
    request.on("data", (part) => (raw += part));
    request.on("end", () => {
      const send = (status: number, body: unknown) => {
        response.writeHead(status, { "Content-Type": "application/json" });
        response.end(JSON.stringify(body));
      };
      if (request.headers.authorization !== `Bearer ${key}`) return send(401, { error: { message: "bad key" } });
      if (request.url?.startsWith("/v1/models")) return send(200, { data: models.map((id) => ({ id })) });
      if (request.url !== "/v1/chat/completions") return send(404, { error: { message: "no such path" } });
      const body = JSON.parse(raw || "{}") as Partial<Asked> & { stream?: boolean };
      if (!body.model) return send(400, { error: { message: "model is required" } });
      asked.push(body as Asked);
      if (body.model === withoutMax && body.reasoning_effort === "max") {
        return send(400, { error: { message: "reasoning_effort: max is not supported by this model" } });
      }
      const last = body.messages!.filter((m) => m.role === "user").at(-1)?.content;
      const text = `收到：${typeof last === "string" ? last : JSON.stringify(last)}`.slice(0, 400);
      const usage = { prompt_tokens: 10, completion_tokens: 5, total_tokens: 15 };
      const base = { id: "c1", created: 1, model: body.model };
      if (!body.stream) {
        return send(200, { ...base, object: "chat.completion", choices: [{ index: 0, message: { role: "assistant", content: text }, finish_reason: "stop" }], usage });
      }
      response.writeHead(200, { "Content-Type": "text/event-stream" });
      const chunk = (choices: unknown[], more = {}) => response.write(`data: ${JSON.stringify({ ...base, object: "chat.completion.chunk", choices, ...more })}\n\n`);
      chunk([{ index: 0, delta: { role: "assistant", content: text }, finish_reason: null }]);
      chunk([{ index: 0, delta: {}, finish_reason: "stop" }]);
      chunk([], { usage });
      response.end("data: [DONE]\n\n");
    });
  });
  await new Promise<void>((ready) => server.listen(0, "127.0.0.1", ready));
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}`, asked, stop: () => server.close() };
}
