import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "vitest";

/** Words the shell no longer uses, by what it says instead. */
const OLD: Record<string, string[]> = {
  待确认: ["等你定", "点头", "先问我", "先问你", "来问你"],
  运行中: ["正在做", "干活", "开工"],
  已完成: ["做完了", "做完的", "做好了", "好了\""],
  失败: ["没做成", "没存上", "没能", "没成功", "没取到", "读不到", "出错了"],
  "已停止 / 已停用": ["停下"],
  "重试 / 取消 / 保存": ["再试一次", "试一试", "不改了", "算了", "存好", "存我的"],
  "暂无… / 无匹配结果": ["还没有", "没有找到", "找不到", "没有匹配"],
  删除: ["忘掉", "删掉", "不要了"],
  "自动执行 / 需确认 / 禁用": ["直接做", "不让用", "不让它"],
  工具与权限: ["能用什么", "能做什么"],
  "渠道 / 会话": ["群和私聊", "哪些聊天", "回话"],
  产物: ["做出来的"],
  批注: ["写意见", "这条意见"],
  创建: ["做一个", "写一个", "新建 Bot"],
  图标: ["图案"],
  模型服务: ["来源于哪", "从哪里找", "接上", "还没接"],
  "确定 / 更换 Bot": ["交给它", "就用它", "交给别的"],
  推理强度: ["思考强度"],
  变更: ["看改动", "改过什么", "改动记录", "谁做的"],
  项目: ["哪个项目"],
  个人资料: ["关于你"],
  Bot: ["助理"],
  忽略: ["先不管"],
  "编码 Agent": ["写代码的引擎"],
};

function* sources(folder: string): Generator<string> {
  for (const entry of readdirSync(folder, { withFileTypes: true })) {
    const path = join(folder, entry.name);
    if (entry.isDirectory()) {
      if (entry.name !== "mock" && entry.name !== "test") yield* sources(path);
    } else if (/\.tsx?$/.test(entry.name) && !/\.test\.|\.gen\./.test(entry.name)) yield path;
  }
}

test("one word per concept", () => {
  const found = [...sources(join(import.meta.dirname, ".."))].flatMap((file) =>
    readFileSync(file, "utf8")
      .split("\n")
      .flatMap((line, i) =>
        Object.entries(OLD).flatMap(([now, old]) => old.filter((phrase) => line.includes(phrase)).map((phrase) => `${file}:${i + 1}: ${phrase} -> ${now}`)),
      ),
  );
  expect(found).toEqual([]);
});
