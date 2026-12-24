import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import { Markdown, nameBareFences } from "./Markdown";

describe("Markdown", () => {
  test("renders **bold** and *italics* without leaking the markers", () => {
    render(<Markdown text={"**做了**重试，*最多* 3 次"} />);
    expect(screen.getByText("做了").tagName).toBe("STRONG");
    expect(screen.getByText("最多").tagName).toBe("EM");
    expect(document.body.textContent).not.toContain("**");
  });

  test("renders a GFM table", () => {
    const { container } = render(<Markdown text={"| 项 | 状态 |\n|-|-|\n| 构建 | 过 |\n| 测试 | 没过 |"} />);
    expect(container.querySelector("table")).not.toBeNull();
    expect(container.querySelectorAll("th")).toHaveLength(2);
    expect(container.querySelectorAll("tbody tr")).toHaveLength(2);
    expect(screen.getByRole("cell", { name: "没过" })).toBeInTheDocument();
  });

  test("renders blockquotes, nested lists and headings", () => {
    const { container } = render(<Markdown text={"## 结论\n\n> 先查上游\n\n1. 第一条\n   - 甲\n   - 乙\n2. 第二条"} />);
    expect(screen.getByRole("heading", { name: "结论" })).toBeInTheDocument();
    expect(container.querySelector("blockquote")?.textContent).toContain("先查上游");
    expect(container.querySelectorAll("ol > li")).toHaveLength(2);
    expect(container.querySelectorAll("ol li ul li")).toHaveLength(2);
  });

  test("highlights a fenced block and copies its source", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    const { container } = render(<Markdown text={"```python\ndef f():\n    return '**x**'\n```"} />);
    const code = container.querySelector("pre code")!;
    expect(code.className).toContain("hljs");
    expect(code.querySelector(".hljs-keyword")?.textContent).toBe("def");
    expect(code.textContent).toContain("'**x**'");
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "复制代码" }));
    });
    expect(writeText).toHaveBeenCalledWith("def f():\n    return '**x**'");
    expect(screen.getByRole("button", { name: "复制代码" })).toHaveTextContent("已复制");
  });

  test("copying without a clipboard (plain http) says so instead of doing nothing", async () => {
    Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true });
    render(<Markdown text={"```sh\nls -la\n```"} />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "复制代码" }));
    });
    expect(screen.getByRole("button", { name: "复制代码" })).toHaveTextContent("复制失败，请手动选择");
  });

  test("a fence without a language still gets a copy button", () => {
    render(<Markdown text={"```\nls -la\n```"} />);
    expect(screen.getByRole("button", { name: "复制代码" })).toBeInTheDocument();
    expect(screen.getByText("ls -la").closest("pre")).not.toBeNull();
  });

  test("links open in a new tab, bare URLs link, javascript: URLs are dropped", () => {
    render(<Markdown text={"[docs](https://example.com) see https://prakta.dev [x](javascript:alert(1))"} />);
    const link = screen.getByRole("link", { name: "docs" });
    expect(link.getAttribute("href")).toBe("https://example.com");
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    expect(screen.getByRole("link", { name: "https://prakta.dev" })).toHaveAttribute("target", "_blank");
    const x = screen.queryByRole("link", { name: "x" });
    expect(x?.getAttribute("href") ?? "").not.toContain("javascript");
  });

  test("a picture from elsewhere is named and linked, a badge links where it leads", () => {
    const { container } = render(
      <Markdown text={"[![CI](https://ci.example.com/b.svg)](https://ci.example.com) ![图](https://example.com/a.png) ![架构](docs/a.png) ![参考][r]\n\n[r]: https://example.com/r.png"} />,
    );
    expect(screen.getByRole("link", { name: "图片：CI" })).toHaveAttribute("href", "https://ci.example.com");
    expect(screen.getByRole("link", { name: "图片：图" })).toHaveAttribute("href", "https://example.com/a.png");
    expect(container.textContent).toBe("图片：CI 图片：图 图片：架构 图片：参考");
  });

  test("a picture that is in the text itself is shown, also by reference", () => {
    const dot = "data:image/gif;base64,R0lGODlhAQABAAAAACw=";
    const { container } = render(<Markdown text={`![甲](${dot}) ![][Image1]\n\n[image1]: <${dot}>`} />);
    expect([...container.querySelectorAll("img")].map((i) => i.getAttribute("src"))).toEqual([dot, dot]);
  });

  test("raw HTML is not rendered", () => {
    const { container } = render(<Markdown text={'<b>bold</b> <img src="x" onerror="alert(1)"> <script>alert(1)</script>'} />);
    expect(container.querySelector("b")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
  });

  test("keeps plain line breaks inside one paragraph", () => {
    const { container } = render(<Markdown text={"第一行\n第二行"} />);
    expect(container.querySelectorAll("p")).toHaveLength(1);
    expect(container.querySelector("p")?.textContent).toBe("第一行\n第二行");
  });
});

describe("nameBareFences", () => {
  test("names opening fences only", () => {
    expect(nameBareFences("```\na\n```\n\n```js\nb\n```")).toBe("```text\na\n```\n\n```js\nb\n```");
    expect(nameBareFences("~~~~\n```\n~~~~")).toBe("~~~~text\n```\n~~~~");
  });
});
