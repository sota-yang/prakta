<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg">
    <img alt="Prakta" src="docs/assets/logo-light.svg" height="64">
  </picture>
</p>

<h3 align="center">有记忆的 Agent，在分支里写代码，由你审阅。</h3>

<p align="center">
  自己部署 · 就在你的聊天里 · 可用 Claude Code、Codex 和 noeta · 一切皆插件
</p>

<p align="center">
  <a href="https://github.com/sota-yang/prakta/actions/workflows/check.yml"><img alt="check" src="https://github.com/sota-yang/prakta/actions/workflows/check.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-0b8262"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-0b8262">
  <a href="https://github.com/sota-yang/noeta"><img alt="Built on noeta" src="https://img.shields.io/badge/built%20on-noeta-ff9a4d"></a>
</p>

<p align="center">
  <a href="#安装">安装</a> ·
  <a href="#工作原理">工作原理</a> ·
  <a href="#插件">插件</a> ·
  <a href="docs/operations.md">运维</a> ·
  <a href="CONTRIBUTING.md">参与贡献</a> ·
  <a href="README.md">English</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-dark.webp">
  <img alt="「今天」页：待确认、运行中和已完成的事，电脑和手机上都能看" src="docs/assets/hero-light.webp">
</picture>

Prakta 是一台只为你和你的 Agent 服务的服务器。在网页、Telegram 或飞书里告诉 Bot 你想做什么，它记得你的习惯，会为这件事开一个任务，把编码 Agent 派到你机器上的 git worktree 里干活，有事要你决定时再来找你。

## 为什么用 Prakta

- **要你处理的事都在一处。** Bot 和编码 Agent 需要你回答的问题，都在同一页等你，并附上做决定所需的信息。可以在这一页、任务里或聊天里回答。
- **Bot 的记忆看得见。** Bot 记住的内容都是 Markdown 文件，可以打开、修改、删除。每晚自动合并重复的记忆，清掉过期的。
- **用你熟悉的编码 Agent。** Claude Code、Codex 和 noeta 各自在独立的 worktree 和分支里工作，可以同时跑几个，服务器重启也不会中断。
- **先审阅，再合并。** 在对话旁边看代码变更，在任意一行写批注，打开分支的终端，然后合并或提 PR。
- **到时间自己开工。** 可以按计划执行，也可以由插件报告的事件触发，例如检查未通过、收到评审请求。
- **说一声就能配置。** 想要新的 Bot、技能或插件，告诉主 Bot 就行。每处改动都能看到前后对比，也能撤销。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/review-dark.webp">
  <img alt="一个任务：左边是对话，右边是编码 Agent 的代码变更，下方询问是否合并" src="docs/assets/review-light.webp">
</picture>

<table>
  <tr>
    <td width="50%">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/channel-dark.webp">
        <img alt="Bot 所在的群聊，以及它向主人提出的问题" src="docs/assets/channel-light.webp">
      </picture>
      <p align="center"><b>聊天。</b>Bot 在群里答疑，要紧的事来问你。</p>
    </td>
    <td width="50%">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/trace-dark.webp">
        <img alt="任务的执行过程，按模型调用列出，其中一次展开了上下文的构成" src="docs/assets/trace-light.webp">
      </picture>
      <p align="center"><b>执行过程。</b>每次模型调用做了什么、用了多少 tokens、上下文里有什么。</p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/memory-dark.webp">
        <img alt="一个 Bot 的记忆，旁边是用来修改它们的对话" src="docs/assets/memory-light.webp">
      </picture>
      <p align="center"><b>记忆。</b>Bot 知道些什么，随时可改。</p>
    </td>
    <td width="50%">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/plugins-dark.webp">
        <img alt="插件和技能" src="docs/assets/plugins-light.webp">
      </picture>
      <p align="center"><b>插件。</b>哪个 Bot 能用什么，由你定。</p>
    </td>
  </tr>
</table>

<sub>图中是真实界面，数据是虚构的。</sub>

## 工作原理

```mermaid
flowchart LR
  you([你]) --> ways["网页 · Telegram · 飞书"]
  ways --> bots
  subgraph server["Prakta 服务器"]
    bots["Bot<br/>指令 · 记忆 · 技能"] --> tasks["任务<br/>每个任务一段对话"]
    tasks --> asks["等你回答的问题"]
  end
  tasks -- 启动 --> daemon
  subgraph machine["你的每台机器"]
    daemon["守护进程"] --> workers["Claude Code · Codex · noeta<br/>每个分支一个 worktree"]
  end
  workers -- 汇报 --> tasks
  asks --> ways
  server --- pg[("Postgres")]
```

Bot 在服务器里运行，底层是 [noeta](https://github.com/sota-yang/noeta)。这个 Agent 运行时把每段对话都存在 Postgres 里，重启后从停下的地方继续。代码背后的概念见 [CONTEXT.md](CONTEXT.md)。

## 安装

需要带 systemd 的 Linux、`uv` 0.12+、Postgres，以及用来构建网页的 Node.js 24+ 和 `pnpm`。没有 Postgres 时，安装程序会询问是否用 Docker 启动一个。

```sh
git clone https://github.com/sota-yang/prakta.git && cd prakta
uv sync && uv run prakta install
```

打开 <http://127.0.0.1:7820>，用安装时显示的令牌登录（`uv run prakta token` 可以再次显示）。第一页会让你连接模型，OpenAI 或 Anthropic 格式的 API 都可以。

安装选项、升级、回滚、备份和接入更多机器：[docs/operations.md](docs/operations.md)。

## 插件

| | Prakta 自带 |
|---|---|
| 编码 Agent | Claude Code、Codex、noeta |
| 聊天 | Telegram（机器人或你自己的账号）、飞书（机器人或你自己的账号） |
| 模型 | OpenAI 或 Anthropic 格式的中转站或 API |
| 页面和文件 | GitHub PR、RSS 和 Atom 订阅、幻灯片和 PDF |
| 日常整理 | 每晚整理记忆 |

插件由一份清单和几个 Python 函数组成。插件返回数据，界面由 Prakta 来画，所以新增一种插件不用写前端代码：

```sh
uv run prakta plugin new my-notes --title "My notes"
```

也可以让 Bot 替你写。开发指南：[docs/plugins.md](docs/plugins.md)。

## 现状

Prakta 还很年轻：没有正式版本，用的就是 `main`，还会有变化。

- 只服务**一个主人**。其他人可以在聊天里和 Bot 对话，但没有账号。
- 界面目前只有**中文**，其他文档是英文。
- 插件以你的权限运行。哪些有防护、哪些没有，见 [SECURITY.md](SECURITY.md)。

## 参与贡献

欢迎提 issue 和 PR，用 Agent 写的也欢迎：[CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可证

[MIT](LICENSE)
