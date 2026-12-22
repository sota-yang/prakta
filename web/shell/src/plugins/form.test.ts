import { describe, expect, test } from "vitest";
import { buildSettingsBody, configuredSecrets, initialFormValues, sortMarket } from "./form";

const fields = [
  { key: "morning_brief", type: "boolean", title: "早报", default: true },
  { key: "brief_time", type: "choice", title: "时间", options: [{ value: "09:00", label: "09:00" }] },
  { key: "retries", type: "number", title: "次数", default: 3 },
  { key: "note", type: "text", title: "备注" },
];
const secrets = [{ key: "BOT_TOKEN", title: "Bot token" }, { key: "APP_SECRET", title: "密钥" }];

describe("initialFormValues", () => {
  test("uses saved values then defaults", () => {
    const v = initialFormValues(fields, { morning_brief: false, note: "hi" });
    expect(v).toMatchObject({ morning_brief: false, note: "hi", brief_time: "", retries: 3 });
  });
  test("does not invent secret values", () => {
    const v = initialFormValues(fields, {});
    expect(Object.keys(v)).not.toContain("BOT_TOKEN");
    expect(Object.keys(v)).not.toContain("APP_SECRET");
  });
});

describe("buildSettingsBody", () => {
  test("converts numbers and keeps typed secrets only when non-blank", () => {
    const body = buildSettingsBody(fields, secrets, { morning_brief: true, brief_time: "09:00", retries: 5, note: "" }, { BOT_TOKEN: "tok" });
    expect(body.retries).toBe(5);
    expect(body.BOT_TOKEN).toBe("tok");
    expect(body.APP_SECRET).toBeUndefined();
  });
  test("blank secret input never wipes a stored secret unless explicitly cleared", () => {
    const body = buildSettingsBody(fields, secrets, {}, { BOT_TOKEN: "   " });
    expect(body.BOT_TOKEN).toBeUndefined();
    const cleared = buildSettingsBody(
      fields,
      secrets,
      {},
      { BOT_TOKEN: "" },
      new Set(["BOT_TOKEN"]),
    );
    expect(cleared.BOT_TOKEN).toBe("");
  });
});

describe("configuredSecrets", () => {
  test("intersects server-reported names with declared fields", () => {
    expect([...configuredSecrets(secrets, ["BOT_TOKEN", "UNKNOWN"])]).toEqual(["BOT_TOKEN"]);
  });
});

describe("sortMarket", () => {
  test("not-installed first preserving curated order", () => {
    const out = sortMarket([
      { name: "Zeta", installed: true },
      { name: "Slack" },
      { name: "Mail" },
    ]);
    expect(out.map((x) => x.name)).toEqual(["Slack", "Mail", "Zeta"]);
  });
});
