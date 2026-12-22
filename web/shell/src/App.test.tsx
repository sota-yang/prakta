import { fireEvent, screen, waitFor, within } from "@testing-library/react";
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
    expect(await screen.findByText("今天完成")).toBeInTheDocument();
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
    expect(await screen.findByText("今天完成")).toBeInTheDocument();
    r.server.use(
      http.get("*/api/sessions/:id/entries", () =>
        HttpResponse.json({ error: { code: "unauthorized", message: "expired" } }, { status: 401 }),
      ),
    );
    const side = document.getElementById("side")!;
    fireEvent.click(await within(side).findByText("我的助理"));
    expect(await screen.findByLabelText("主人令牌")).toBeInTheDocument();
  });
});

describe("overview", () => {
  test("renders the five figures, the waiting asks and cards from the API", async () => {
    const r = renderApp("#/");
    cleanup = r.cleanup;
    await screen.findByText("今天完成");
    expect(screen.getAllByText("合并 PR #41 并部署？").length).toBeGreaterThan(0);
    expect(screen.getByText("这样回客户甲？")).toBeInTheDocument();
    expect(await screen.findByText("值得你看")).toBeInTheDocument();
    await waitFor(() => expect(document.title).toBe("(2) Prakta"));
  });
});
