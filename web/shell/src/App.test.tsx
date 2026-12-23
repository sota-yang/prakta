import { fireEvent, screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, expect, test } from "vitest";
import { renderApp } from "./test/renderApp";
import { click, left, type } from "./test/user";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

const unauthorized = (message: string) => HttpResponse.json({ error: { code: "unauthorized", message } }, { status: 401 });

test("a 401 shows the login page; a wrong token says so, the right one opens the shell", async () => {
  const r = await renderApp("#/", { signedOut: true });
  cleanup = r.cleanup;
  const token = await screen.findByLabelText("主人令牌");
  expect(token).toHaveAttribute("type", "password");
  const go = screen.getByRole("button", { name: "登录" });
  expect(go).toBeDisabled();

  r.server.use(http.post("*/api/auth/login", () => unauthorized("bad token"), { once: true }));
  type(token, "wrong");
  await click(go);
  expect(await screen.findByRole("alert")).toHaveTextContent("令牌不对");

  type(token, "ptok_test");
  await click(go);
  expect(await screen.findByRole("heading", { name: "有 3 件事等你定" })).toBeInTheDocument();
  expect(screen.queryByLabelText("主人令牌")).not.toBeInTheDocument();
});

test("a later 401 from any call goes back to the login page", async () => {
  const r = await renderApp("#/");
  cleanup = r.cleanup;
  await screen.findByRole("heading", { name: "有 3 件事等你定" });
  r.server.use(http.get("*/api/sessions/:id/entries", () => unauthorized("expired")));
  fireEvent.click(await left().findByRole("button", { name: "relaydesk 客服" }));
  expect(await screen.findByLabelText("主人令牌")).toBeInTheDocument();
});
