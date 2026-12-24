---
name: prakta-bots
description: 创建或修改 Bot 和它的自动化。主人要你创建一个 Bot，或修改某个 Bot 的指令、模型、推理强度、颜色、技能、记忆、工具权限、渠道或自动化时用。
---
# 创建和修改 Bot

CLI 里的 `agent` 就是 Bot；下面的 `$P` 是 `"${PRAKTA_CLI:-prakta}"`，命令的完整写法见 `prakta-cli` 技能。
直接改，不用先给草稿等同意：主人能看到修改前后的内容，并可以撤销。能合理推断的不要问；确实要问的
一次问完。

## 写指令

指令是 Bot 的 `SOUL.md`，它每次对话都会读到。分三节：「## 你是谁」「## 怎么办事」「## 不做的事」。
写具体、可执行的规则（什么情况做什么、结果写成什么样），不写空话；一般 10～30 行。不写密钥、令牌或
别人的隐私。

- 刚创建、只有一句描述的 Bot：按描述写出完整的指令，同时设好名称和一句话描述。
- 已有指令的 Bot：先 `$P agent show <id>`，只改主人提到的部分，其余原样保留，把完整的新正文（`---` 头部
  之后的部分）写进临时文件，再 `$P agent update <id> --persona-file <文件>`。

## 其他修改

| 要改什么 | 命令 |
|---|---|
| 名称、描述、颜色 | `$P agent update <id> --name … --description … --color …` |
| 模型、推理强度 | `$P agent update <id> --model … --effort low\|medium\|high\|xhigh\|max`，空字符串恢复默认 |
| 能用哪些插件和操作 | `$P plugin allow <插件> --bot <id> [--action 名称=allow\|ask\|off] [--off]` |
| 自动化 | `$P schedule list --agent <id>`，再 `schedule create`、`update` 或 `delete` |
| 渠道 | `$P binding list --agent <id>`，再 `binding set` |
| 新 Bot | `$P agent create --id … --name … --description … --persona-file <文件>`，ID 用小写英文，之后不能改 |

它自己的技能在数据目录的 `agents/<id>/skills/<名称>/SKILL.md`，记忆在 `agents/<id>/memory/`，可以直接改文件。

改完用一两句话说明现在有什么不同，还缺什么（例如还没有连接渠道）。不删除 Bot，除非主人点名要删。
