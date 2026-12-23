import { fireEvent, screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test } from "vitest";
import { renderApp } from "./test/renderApp";

let cleanup: (() => void) | undefined;
afterEach(() => {
  cleanup?.();
  cleanup = undefined;
});

describe("auth", () => {
  test("a 401 shows the login screen; the token logs in and the shell loads", async () => {
    const r = renderApp("#/", { signedOut: true });
    cleanup = r.cleanup;
    const input = await screen.findByLabelText("主人令牌");
    fireEvent.change(input, { target: { value: "ptok_test" } });
    fireEvent.click(screen.getByRole("button", { name: "登录" }));
    expect(await screen.findByText("今天要做什么？")).toBeInTheDocument();
    expect(screen.queryByLabelText("主人令牌")).not.toBeInTheDocument();
  });

  test("login is a plain token field with a 登录 button, no chat composer", async () => {
    const r = renderApp("#/", { signedOut: true });
    cleanup = r.cleanup;
    const input = await screen.findByLabelText("主人令牌");
    expect(input).toHaveAttribute("type", "password");
    expect(input.closest(".comp")).toBeNull();
    expect(screen.getByText(/secrets\.json/)).toBeInTheDocument();
    const go = screen.getByRole("button", { name: "登录" });
    expect(go).toHaveTextContent("登录");
    expect(go).toBeDisabled();
    r.server.use(
      http.post("*/api/auth/login", () =>
        HttpResponse.json({ error: { code: "unauthorized", message: "bad token" } }, { status: 401 }),
      ),
    );
    fireEvent.change(input, { target: { value: "wrong" } });
    fireEvent.click(go);
    expect(await screen.findByRole("alert")).toHaveTextContent("令牌不对");
  });

  test("a later 401 from any call sends the shell back to login", async () => {
    const r = renderApp("#/");
    cleanup = r.cleanup;
    expect(await screen.findByText("今天要做什么？")).toBeInTheDocument();
    r.server.use(
      http.get("*/api/sessions/:id/entries", () =>
        HttpResponse.json({ error: { code: "unauthorized", message: "expired" } }, { status: 401 }),
      ),
    );
    const side = await screen.findByRole("complementary", { name: "侧栏" });
    fireEvent.click(await within(side).findByText("我的助理"));
    expect(await screen.findByLabelText("主人令牌")).toBeInTheDocument();
  });
});
