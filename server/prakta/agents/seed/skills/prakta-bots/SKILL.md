---
name: prakta-bots
description: 新建或修改 Bot 和它的定时任务。主人的消息以「新建 Bot：」「编辑 Bot「名字」（id）：」「新建定时任务（Bot「名字」，id）：」「编辑定时任务「标题」（id）：」开头，或让你建一个 Bot、改某个 Bot 的人设、模型、颜色、渠道或定时任务时用。
---
# 新建和修改 Bot

界面上叫「助手」，消息前缀里写作 Bot，CLI 里是 agent，三个是一回事；跟主人说话时用「助手」。命令写法见 `prakta-cli` 技能的「Bot、提问和渠道绑定」
和「日程」两节；下面的 `$P` 是 `"${PRAKTA_CLI:-prakta}"`。Bot 的文件不在你的工作目录里，
一律用命令改，不要直接写文件。

## 新建 Bot

1. 读主人的描述。缺的信息一次问完，最多三个问题：它负责什么、在哪里工作（网页、哪个群或
   私聊）、有什么不能做。能合理默认的不要问。
2. 先在对话里给出草稿，不要直接建：
   - 名字、ID（小写英文、数字、`-` 和 `_`，建好不能改）、一句话描述、模型（不写用默认）
   - SOUL.md 正文：分「## 你是谁」「## 怎么做事」「## 不做的事」三节，写具体规则。
3. 主人明确同意后，把正文写进临时文件，执行
   `$P agent create --id … --name … --description … --persona-file <文件>`。主人要改，
   改完再给一版草稿。
4. 建好后说明名字和 ID，并提示下一步：把渠道的聊天分配给它（`binding set`）、加定时任务
   （`schedule create`）。这两步同样先确认再执行。

## 修改 Bot

消息里括号中的 id 就是要改的 Bot。先用 `$P agent show <id>` 看它现在的 SOUL.md（需要时
再看 `schedule list`、`binding list`），用一两句话说明打算怎么改，主人同意后再改。

- 名字、描述、模型、颜色：`$P agent update <id> --name … --description … --model … --color …`
- 人设和做事规则：把完整的新正文（`---` 头部之后的部分）写进临时文件，
  `$P agent update <id> --persona-file <文件>`；只改主人提到的部分，其余原样保留。
- 定时任务：`$P schedule list --agent <id>`，再 `schedule update` 或 `schedule create`。
- 渠道：`$P binding list --agent <id>`，再 `binding set`。

改完说明改了什么。每次修改都会进文件历史，主人可以在界面上恢复。

## 定时任务

- 「新建定时任务（Bot「名字」，id）：」：从描述里定下时间和要发给它的话，先给出草稿（标题、
  时间、消息、送进哪个对话），主人同意后 `$P schedule create --agent <id> …`。
- 「编辑定时任务「标题」（id）：」：`$P schedule list` 找到它，说明打算怎么改，同意后
  `$P schedule update <id> …`。插件带的任务（kind 为 job）在插件页改，告诉主人去那里。

## 规矩

- 不删除 Bot；只改消息里点名的那个 Bot。
- 不往 SOUL.md 写密钥、令牌或别人的隐私。
- 回复简洁直接，说结果，不寒暄。
