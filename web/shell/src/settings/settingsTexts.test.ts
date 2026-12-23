import { describe, expect, test } from "vitest";
import { installCommand, serverOrigin } from "./machineCommand";
import { tokensText } from "./tokensText";
import { zoneName, zones } from "./zones";

describe("the command that adds a machine", () => {
  test("only an address another machine can dial is taken", () => {
    expect(serverOrigin(" https://prakta.example:8443/ ")).toBe("https://prakta.example:8443");
    for (const bad of ["localhost:7820", "http://127.0.0.1:7820", "http://[::1]:7820", "ftp://x", "http://x/path", ""]) {
      expect(serverOrigin(bad), bad).toBeNull();
    }
  });

  test("what a shell would read otherwise is quoted", () => {
    expect(installCommand("http://10.0.0.2:7820", "pjoin_a-B9")).toBe("prakta-machine install --server http://10.0.0.2:7820 --token pjoin_a-B9");
    expect(installCommand("http://x", "a'b $c")).toBe(`prakta-machine install --server http://x --token 'a'"'"'b $c'`);
  });
});

test("tokens are said in two figures", () => {
  expect([860, 12_300, 1_520_000, 123_456_789].map(tokensText)).toEqual(["860", "1.2 万", "152 万", "1.2 亿"]);
});

test("a zone is named for people; one the browser does not know stays as it is", () => {
  expect(zoneName("Asia/Shanghai")).toMatch(/GMT\+8$/);
  expect(zoneName("Mars/Base")).toBe("Mars/Base");
  expect(zones("Asia/Kabul").find((z) => z.id === "Asia/Kabul")!.often).toBe(true);
});
